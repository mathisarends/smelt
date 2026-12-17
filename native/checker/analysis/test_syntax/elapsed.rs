//! Assertions on the time between two clock readings.
use super::helpers::scope_nodes;
use super::sleeps::{CLOCKS, Scope, has_virtual_clock};
use super::{TestFunction, TestModule};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::walk::{NodeKey, TreeNode, expression_key, nodes_below};
use ruff_python_ast::{Expr, ExprCall, Operator, Stmt};
use ruff_text_size::{Ranged, TextSize};
use std::collections::{HashMap, HashSet};

const COMPARING_ASSERTIONS: [&str; 6] = [
    "unittest.TestCase.assertLess",
    "unittest.TestCase.assertLessEqual",
    "unittest.TestCase.assertGreater",
    "unittest.TestCase.assertGreaterEqual",
    "unittest.TestCase.assertEqual",
    "unittest.TestCase.assertAlmostEqual",
];
/// Builtins that keep a duration a duration.
const CONVERSIONS: [&str; 4] = ["round", "int", "float", "abs"];

/// One check that compares a measured run time.
pub struct ElapsedAssertion<'a, 'm> {
    pub function: &'m str,
    pub scope: Scope,
    pub offset: TextSize,
    pub check: &'a Expr,
    pub clock: &'m str,
}

/// The run-time checks of the tests and of the helpers they run directly.
pub fn elapsed_assertions<'a, 'm>(module: &'m TestModule<'a>) -> Vec<ElapsedAssertion<'a, 'm>> {
    if !module
        .calls
        .iter()
        .any(|call| CLOCKS.contains(&call.qualified.as_str()))
    {
        return Vec::new();
    }
    let mut found = Vec::new();
    let mut helpers = HashSet::new();
    for test in module.tests.iter().filter(|test| !controls_clock(test)) {
        collect(module, (Scope::Test, test), &mut found);
        for call in test.helpers.iter().filter(|call| call.runs_directly) {
            if helpers.insert(call.line) {
                let helper = &module.helpers[&call.line];
                collect(module, (Scope::Helper, helper), &mut found);
            }
        }
    }
    found
}

fn collect<'a, 'm>(
    module: &'m TestModule<'a>,
    (scope, function): (Scope, &'m TestFunction<'a>),
    found: &mut Vec<ElapsedAssertion<'a, 'm>>,
) {
    let timings = Timings::of(function, module);
    let mut push = |offset, check, clock| {
        found.push(ElapsedAssertion {
            function: &function.name,
            scope,
            offset,
            check,
            clock,
        });
    };
    for statement in &function.assertions {
        if let Stmt::Assert(node) = statement
            && let Some(clock) = timings.compared(&node.test)
        {
            push(node.start(), &*node.test, clock);
        }
    }
    for call in &function.calls {
        if COMPARING_ASSERTIONS.contains(&call.qualified.as_str())
            && let Expr::Call(node) = call.node
            && let Some(clock) = timings.any_elapsed(node.arguments.args.iter().take(2))
        {
            push(node.start(), call.node, clock);
        }
    }
}

/// Whether the test replaces or skips the clock, so that its readings are exact.
fn controls_clock(test: &TestFunction<'_>) -> bool {
    has_virtual_clock(test.node)
        || !test.clock_replacements.is_empty()
        || test.calls.iter().any(|call| {
            let Expr::Call(node) = call.node else {
                return false;
            };
            call.is_patch()
                && node.arguments.args.iter().any(|argument| {
                    let Expr::StringLiteral(text) = argument else {
                        return false;
                    };
                    let target = text.value.to_str().rsplit('.').next().unwrap_or_default();
                    CLOCKS
                        .iter()
                        .any(|clock| clock.rsplit('.').next() == Some(target))
                })
        })
}

#[derive(Clone, Copy)]
struct Measured<'m> {
    clock: &'m str,
    /// A time span rather than a point in time.
    elapsed: bool,
}

/// What the names and helper calls of one function measure.
struct Timings<'a, 'm> {
    function: &'m TestFunction<'a>,
    names: HashMap<&'a str, Measured<'m>>,
    /// Calls of helpers that return the time they took.
    measuring: HashMap<NodeKey, &'m str>,
}

impl<'a, 'm> Timings<'a, 'm> {
    fn of(function: &'m TestFunction<'a>, module: &'m TestModule<'a>) -> Self {
        let measuring = function
            .helpers
            .iter()
            .filter_map(|call| {
                let helper = Timings::of(&module.helpers[&call.line], module);
                Some((expression_key(call.node), helper.returned()?))
            })
            .collect();
        let mut timings = Self {
            function,
            names: HashMap::new(),
            measuring,
        };
        timings.resolve_names();
        timings
    }

    /// Keep a name when every binding of it measures the same kind of value.
    fn resolve_names(&mut self) {
        let body = &self.function.node.body;
        let counts = BindingCounts::of_statements(body);
        let mut values: HashMap<&'a str, Vec<&'a Expr>> = HashMap::new();
        for node in scope_nodes(body) {
            let (targets, value): (Vec<&Expr>, &Expr) = match node {
                TreeNode::Statement(Stmt::Assign(item)) => {
                    (item.targets.iter().collect(), &item.value)
                }
                TreeNode::Statement(Stmt::AnnAssign(item)) => match item.value.as_deref() {
                    Some(value) => (vec![&item.target], value),
                    None => continue,
                },
                TreeNode::Expression(Expr::Named(item)) => (vec![&item.target], &item.value),
                _ => continue,
            };
            for target in targets {
                if let Expr::Name(name) = target {
                    values.entry(name.id.as_str()).or_default().push(value);
                }
            }
        }
        values.retain(|name, values| counts.get(name) == values.len());
        // A duration can be named after the readings it subtracts.
        loop {
            let resolved: Vec<(&'a str, Measured<'m>)> = values
                .iter()
                .filter_map(|(name, values)| Some((*name, self.shared(values)?)))
                .collect();
            if resolved.is_empty() {
                return;
            }
            for (name, measured) in resolved {
                values.remove(name);
                self.names.insert(name, measured);
            }
        }
    }

    fn shared(&self, values: &[&Expr]) -> Option<Measured<'m>> {
        let (first, rest) = values.split_first()?;
        let measured = self.measure(first)?;
        rest.iter()
            .all(|value| {
                self.measure(value)
                    .is_some_and(|other| other.elapsed == measured.elapsed)
            })
            .then_some(measured)
    }

    fn measure(&self, expression: &Expr) -> Option<Measured<'m>> {
        match expression {
            Expr::Name(name) => self.names.get(name.id.as_str()).copied(),
            Expr::Named(node) => self.measure(&node.value),
            Expr::Await(node) => self.measure(&node.value),
            Expr::Call(node) => self.measure_call(expression, node),
            Expr::BinOp(node) => {
                let (left, right) = (self.measure(&node.left), self.measure(&node.right));
                if let Some(span) = [left, right].into_iter().flatten().find(|it| it.elapsed) {
                    return Some(span);
                }
                // Only two readings make a run time; `deadline - now()` is a budget.
                (node.op == Operator::Sub && right.is_some()).then_some(())?;
                left.map(|reading| Measured {
                    elapsed: true,
                    ..reading
                })
            }
            _ => None,
        }
    }

    fn measure_call(&self, expression: &Expr, node: &ExprCall) -> Option<Measured<'m>> {
        if let Some(clock) = self.measuring.get(&expression_key(expression)) {
            return Some(Measured {
                clock,
                elapsed: true,
            });
        }
        if let Some(clock) = self
            .function
            .call_name(expression)
            .filter(|name| CLOCKS.contains(name))
        {
            return Some(Measured {
                clock,
                elapsed: false,
            });
        }
        let operand = match node.func.as_ref() {
            Expr::Name(name) if CONVERSIONS.contains(&name.id.as_str()) => {
                node.arguments.args.first()?
            }
            Expr::Attribute(method) if method.attr.as_str() == "total_seconds" => &method.value,
            _ => return None,
        };
        self.measure(operand).filter(|measured| measured.elapsed)
    }

    fn any_elapsed<'e>(&self, operands: impl IntoIterator<Item = &'e Expr>) -> Option<&'m str> {
        operands
            .into_iter()
            .filter_map(|operand| self.measure(operand))
            .find(|measured| measured.elapsed)
            .map(|measured| measured.clock)
    }

    /// The clock behind a run time that a comparison in `test` checks.
    fn compared(&self, test: &Expr) -> Option<&'m str> {
        nodes_below(TreeNode::Expression(test))
            .into_iter()
            .find_map(|node| match node {
                TreeNode::Expression(Expr::Compare(compare)) => self.any_elapsed(&compare.operands),
                _ => None,
            })
    }

    /// The clock when every `return` of the function gives the time it measured.
    fn returned(&self) -> Option<&'m str> {
        let mut clock = None;
        for node in scope_nodes(&self.function.node.body) {
            if let TreeNode::Statement(Stmt::Return(item)) = node {
                clock = Some(self.any_elapsed(item.value.as_deref())?);
            }
        }
        clock
    }
}
