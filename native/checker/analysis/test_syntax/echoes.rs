//! Outcome checks that compare a result with a value the test configured itself.
use super::binding::is_patch_call;
use super::outcomes::Evidence;
use super::{TestFunction, TestModule};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::dump::dump_expr;
use crate::checker::analysis::walk::{TreeNode, expression_key, nodes_below};
use ruff_python_ast::{CmpOp, Expr, ExprCall, Number, Stmt, UnaryOp};
use ruff_text_size::{Ranged, TextSize};
use std::collections::{HashMap, HashSet};

/// Attributes that read what a mock recorded rather than what the code returned.
const RECORDED: [&str; 10] = [
    "called",
    "call_count",
    "call_args",
    "call_args_list",
    "await_count",
    "await_args",
    "await_args_list",
    "mock_calls",
    "method_calls",
    "awaited",
];

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum EchoKind {
    /// The expected value is a configured mock return value.
    MockReturn,
    /// The expected value is an argument the test passed to a production constructor.
    ConstructorArgument,
}

impl EchoKind {
    pub const fn label(self) -> &'static str {
        match self {
            Self::MockReturn => "mock_return",
            Self::ConstructorArgument => "constructor_argument",
        }
    }
}

/// One outcome check that only repeats a configured value.
pub struct Echo<'a> {
    pub offset: TextSize,
    pub kind: EchoKind,
    pub value: &'a Expr,
}

/// A test whose every outcome check is an echo or a mock interaction assertion.
pub struct EchoReview<'a> {
    pub echoes: Vec<Echo<'a>>,
    pub interactions: usize,
}

/// The test's echoes, when no outcome check in it is independent of its setup.
pub fn echoed_expectations<'a>(
    test: &TestFunction<'a>,
    module: &TestModule<'a>,
    configured: &[String],
) -> Option<EchoReview<'a>> {
    let evidence = test.outcome_evidence(module, configured);
    if evidence.is_empty() {
        return None;
    }
    let setup = Setup::of(test, module.parsed.text.text.as_str());
    let mut review = EchoReview {
        echoes: Vec::new(),
        interactions: 0,
    };
    for item in evidence {
        match item {
            Evidence::Assert(statement) => {
                if let Some(echo) = setup.assertion(statement) {
                    review.echoes.push(echo);
                } else if reads_recorded_calls(statement) {
                    review.interactions += 1;
                } else {
                    return None;
                }
            }
            Evidence::Call(call) => {
                let interaction = test
                    .calls
                    .iter()
                    .find(|item| expression_key(item.node) == expression_key(call))
                    .is_some_and(|item| item.interaction_assertion());
                if interaction {
                    review.interactions += 1;
                } else {
                    review.echoes.push(setup.unittest_assertion(test, call)?);
                }
            }
        }
    }
    (!review.echoes.is_empty()).then_some(review)
}

/// The values a test configures, and the production instances it builds from them.
struct Setup<'a> {
    source: &'a str,
    body: &'a [Stmt],
    returns: HashSet<String>,
    /// Names bound once to a production constructor call, by the statement index.
    constructed: HashMap<&'a str, (usize, &'a ExprCall)>,
}

/// Words that name a positive validation test, whose construction is the check.
const ACCEPTANCE: [&str; 5] = ["accept", "allow", "valid", "permit", "tolerat"];

impl<'a> Setup<'a> {
    fn of(test: &TestFunction<'a>, source: &'a str) -> Self {
        let body = test.node.body.as_slice();
        let counts = BindingCounts::of_statements(body);
        let stable = |name: &str| counts.get(name) <= 1;
        // What each replaced callable returns, by a key for the callable.
        let mut configured: Vec<(Target, Option<String>)> = Vec::new();
        for node in nodes_below(TreeNode::Statement(test.statement)) {
            let TreeNode::Statement(Stmt::Assign(assignment)) = node else {
                continue;
            };
            for target in &assignment.targets {
                if let Expr::Attribute(attribute) = target
                    && attribute.attr.as_str() == "return_value"
                {
                    configured.push((
                        Target::of(source, &attribute.value),
                        value_key(source, &assignment.value, &stable),
                    ));
                } else if let Expr::Name(name) = target
                    && let Expr::Attribute(attribute) = assignment.value.as_ref()
                    && attribute.attr.as_str() == "return_value"
                    && stable(name.id.as_str())
                {
                    configured.push((
                        Target::of(source, &attribute.value),
                        Some(format!("name:{}", name.id)),
                    ));
                }
            }
        }
        for call in test.calls.iter().filter(|call| call.is_mock()) {
            let Expr::Call(node) = call.node else {
                continue;
            };
            for keyword in &node.arguments.keywords {
                if keyword
                    .arg
                    .as_ref()
                    .is_some_and(|arg| arg.as_str() == "return_value")
                {
                    configured.push((
                        Target::replaced(test, source, call.node),
                        value_key(source, &keyword.value, &stable),
                    ));
                }
            }
        }
        let mut values: HashMap<&str, HashSet<Option<&str>>> = HashMap::new();
        for (target, value) in &configured {
            values
                .entry(target.key.as_str())
                .or_default()
                .insert(value.as_deref());
        }
        // A test that configures one callable with several values checks which one
        // the subject picks, and a replaced clock stamps the value it returns.
        let returns = configured
            .iter()
            .filter(|(target, _)| values[target.key.as_str()].len() == 1 && !target.clock)
            .filter_map(|(_, value)| value.clone())
            .collect();
        let mut constructed = HashMap::new();
        let name = test
            .name
            .rsplit('.')
            .next()
            .unwrap_or_default()
            .to_lowercase();
        let acceptance = ACCEPTANCE.iter().any(|word| name.contains(word));
        for (index, statement) in body.iter().enumerate().filter(|_| !acceptance) {
            if let Stmt::Assign(assignment) = statement
                && let [Expr::Name(name)] = assignment.targets.as_slice()
                && let Expr::Call(call) = assignment.value.as_ref()
                && test
                    .constructions
                    .contains(&expression_key(&assignment.value))
                && counts.get(name.id.as_str()) == 1
            {
                constructed.insert(name.id.as_str(), (index, call));
            }
        }
        Self {
            source,
            body,
            returns,
            constructed,
        }
    }

    fn assertion(&self, statement: &'a Stmt) -> Option<Echo<'a>> {
        let Stmt::Assert(node) = statement else {
            return None;
        };
        let Expr::Compare(compare) = node.test.as_ref() else {
            return None;
        };
        let ([op], [right]) = (&*compare.ops, compare.comparators()) else {
            return None;
        };
        if !matches!(op, CmpOp::Eq | CmpOp::Is) {
            return None;
        }
        let left = compare.first_operand();
        self.pair(statement, left, right)
            .or_else(|| self.pair(statement, right, left))
    }

    /// `self.assertEqual(result, expected)` and `self.assertIs(result, expected)`.
    fn unittest_assertion(&self, test: &TestFunction<'a>, call: &'a Expr) -> Option<Echo<'a>> {
        let name = test.call_name(call)?;
        if !matches!(
            name,
            "unittest.TestCase.assertEqual" | "unittest.TestCase.assertIs"
        ) {
            return None;
        }
        let Expr::Call(node) = call else {
            return None;
        };
        let [first, second, ..] = node.arguments.args.as_ref() else {
            return None;
        };
        let statement = self
            .body
            .iter()
            .find(|statement| statement.range().contains_range(call.range()))?;
        self.pair(statement, first, second)
            .or_else(|| self.pair(statement, second, first))
    }

    /// Whether `expected` echoes setup that `actual` was not simply read from.
    fn pair(&self, statement: &'a Stmt, actual: &'a Expr, expected: &'a Expr) -> Option<Echo<'a>> {
        let echo = |kind| Echo {
            offset: statement.start(),
            kind,
            value: expected,
        };
        if is_return_value(expected) && !is_return_value(actual) {
            return Some(echo(EchoKind::MockReturn));
        }
        let always = |_: &str| true;
        let key = value_key(self.source, expected, &always)?;
        if self.returns.contains(&key)
            && value_key(self.source, actual, &always).as_ref() != Some(&key)
        {
            return Some(echo(EchoKind::MockReturn));
        }
        let Expr::Attribute(read) = actual else {
            return None;
        };
        let Expr::Name(owner) = read.value.as_ref() else {
            return None;
        };
        let (built, call) = self.constructed.get(owner.id.as_str())?;
        let argument = call.arguments.keywords.iter().find(|keyword| {
            keyword
                .arg
                .as_ref()
                .is_some_and(|arg| arg.as_str() == read.attr.as_str())
        })?;
        let checked = self
            .body
            .iter()
            .position(|item| std::ptr::eq(item, statement))?;
        let untouched = self.body[built + 1..checked]
            .iter()
            .all(|item| item.is_assert_stmt() || !mentions(item, owner.id.as_str()));
        (untouched && value_key(self.source, &argument.value, &always) == Some(key))
            .then(|| echo(EchoKind::ConstructorArgument))
    }
}

/// The callable a configured return value belongs to.
struct Target {
    key: String,
    /// Whether the callable's name says it reads a clock.
    clock: bool,
}

impl Target {
    /// A callable named by an expression, such as `client.create_page`.
    fn of(source: &str, expression: &Expr) -> Self {
        let name = match expression {
            Expr::Attribute(attribute) => attribute.attr.as_str(),
            Expr::Name(name) => name.id.as_str(),
            _ => "",
        };
        Self {
            key: dump_expr(source, expression),
            clock: is_clock(name),
        }
    }

    /// The callable a mock or patch call replaces.
    fn replaced(test: &TestFunction<'_>, source: &str, call: &Expr) -> Self {
        let patched =
            std::iter::successors(Some(TreeNode::Expression(call)), |node| test.parent(*node))
                .take(3)
                .find_map(|node| match node {
                    TreeNode::Expression(expression @ Expr::Call(node))
                        if test.call_name(expression).is_some_and(is_patch_call) =>
                    {
                        Some((expression, node))
                    }
                    _ => None,
                });
        if let Some((expression, node)) = patched {
            let arguments = &node.arguments.args;
            let object = test
                .call_name(expression)
                .is_some_and(|name| name.ends_with(".object"));
            let named = if object {
                arguments.get(1)
            } else {
                arguments.first()
            };
            let name = match named {
                Some(Expr::StringLiteral(text)) => text.value.to_str(),
                _ => "",
            };
            let receiver = if object { arguments.first() } else { None };
            return Self {
                key: format!(
                    "patch:{}:{name}",
                    receiver.map_or_else(String::new, |item| dump_expr(source, item))
                ),
                clock: is_clock(name.rsplit('.').next().unwrap_or(name)),
            };
        }
        match test.parent(TreeNode::Expression(call)) {
            Some(TreeNode::Statement(Stmt::Assign(assignment)))
                if assignment.targets.len() == 1 =>
            {
                Self::of(source, &assignment.targets[0])
            }
            _ => Self {
                key: format!("call:{}", usize::from(call.start())),
                clock: false,
            },
        }
    }
}

fn is_clock(name: &str) -> bool {
    let name = name.trim_start_matches('_');
    name.contains("clock")
        || matches!(
            name,
            "now"
                | "utcnow"
                | "today"
                | "time"
                | "time_ns"
                | "monotonic"
                | "monotonic_ns"
                | "perf_counter"
                | "perf_counter_ns"
                | "timestamp"
        )
}

fn is_return_value(expression: &Expr) -> bool {
    matches!(expression, Expr::Attribute(attribute) if attribute.attr.as_str() == "return_value")
}

/// A comparable key for a value distinctive enough to echo, or `None`.
///
/// `None`, booleans, zero and empty literals say too little about their origin.
fn value_key(source: &str, expression: &Expr, stable: &dyn Fn(&str) -> bool) -> Option<String> {
    let distinctive = match expression {
        Expr::Name(name) => return stable(name.id.as_str()).then(|| format!("name:{}", name.id)),
        Expr::Attribute(attribute) => dotted(&attribute.value),
        Expr::StringLiteral(text) => !text.value.to_str().is_empty(),
        Expr::BytesLiteral(bytes) => bytes.value.bytes().next().is_some(),
        Expr::NumberLiteral(number) => !is_zero(&number.value),
        Expr::UnaryOp(operation) if operation.op == UnaryOp::USub => matches!(
            operation.operand.as_ref(),
            Expr::NumberLiteral(number) if !is_zero(&number.value)
        ),
        Expr::Tuple(item) => !item.elts.is_empty(),
        Expr::List(item) => !item.elts.is_empty(),
        Expr::Set(item) => !item.elts.is_empty(),
        Expr::Dict(item) => !item.items.is_empty(),
        Expr::Call(_) => true,
        _ => false,
    };
    distinctive.then(|| dump_expr(source, expression))
}

fn dotted(expression: &Expr) -> bool {
    match expression {
        Expr::Name(_) => true,
        Expr::Attribute(attribute) => dotted(&attribute.value),
        _ => false,
    }
}

pub fn is_zero(number: &Number) -> bool {
    match number {
        Number::Int(value) => value.as_u64() == Some(0),
        Number::Float(value) => *value == 0.0,
        Number::Complex { real, imag } => *real == 0.0 && *imag == 0.0,
    }
}

fn mentions(statement: &Stmt, name: &str) -> bool {
    nodes_below(TreeNode::Statement(statement)).into_iter().any(
        |node| matches!(node, TreeNode::Expression(Expr::Name(item)) if item.id.as_str() == name),
    )
}

fn reads_recorded_calls(statement: &Stmt) -> bool {
    nodes_below(TreeNode::Statement(statement))
        .into_iter()
        .any(|node| {
            matches!(node, TreeNode::Expression(Expr::Attribute(item))
                if RECORDED.contains(&item.attr.as_str()) || item.attr.as_str().starts_with("assert_"))
        })
}
