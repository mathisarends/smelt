//! Real sleeps in the code a test module runs, and the loops that poll with them.
use super::echoes::is_zero;
use super::{TestFunction, TestModule};
use crate::checker::analysis::walk::{NodeKey, TreeNode, children, expression_key, nodes_below};
use ruff_python_ast::{Expr, ExprCall, Stmt, StmtFunctionDef, StmtWhile};
use std::collections::{HashMap, HashSet};

const ASYNC_SLEEPS: [&str; 3] = ["asyncio.sleep", "anyio.sleep", "trio.sleep"];
const BLOCKING_SLEEP: &str = "time.sleep";
/// Calls that read a clock which advances by itself.
pub const CLOCKS: [&str; 14] = [
    "time.time",
    "time.time_ns",
    "time.monotonic",
    "time.monotonic_ns",
    "time.perf_counter",
    "time.perf_counter_ns",
    "time.process_time",
    "time.process_time_ns",
    "timeit.default_timer",
    "asyncio.AbstractEventLoop.time",
    "anyio.current_time",
    "trio.current_time",
    "datetime.datetime.now",
    "datetime.datetime.utcnow",
];
/// Iterables that only count attempts.
const COUNTERS: [&str; 3] = ["builtins.range", "itertools.count", "itertools.repeat"];
const EXPECTED_ERRORS: [&str; 3] = [
    "pytest.raises",
    "unittest.TestCase.assertRaises",
    "unittest.TestCase.assertRaisesRegex",
];
/// Fixtures that let trio and anyio skip the time a test sleeps.
const VIRTUAL_CLOCKS: [&str; 2] = ["autojump_clock", "mock_clock"];

/// How a function takes part in a test run.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Scope {
    Test,
    Fixture,
    Helper,
}

impl Scope {
    pub const fn label(self) -> &'static str {
        match self {
            Self::Test => "test",
            Self::Fixture => "fixture",
            Self::Helper => "helper",
        }
    }
}

/// One sleep that takes real time.
pub struct RealSleep<'a> {
    pub function: String,
    pub scope: Scope,
    pub node: &'a Expr,
    pub operation: &'static str,
    pub duration: &'a Expr,
    /// The innermost enclosing loop that sleeps until a state changes.
    pub polling_loop: Option<&'a Stmt>,
    /// A test or fixture runs the sleep itself, and no expected error interrupts it.
    pub blocks_test: bool,
}

/// The sleeps of tests, fixtures and same-file helpers, in that order.
///
/// Nested functions that no test calls, lambdas and methods are fakes or callbacks
/// for the code under test, so their sleeps are left out.
pub fn real_sleeps<'a>(module: &TestModule<'a>) -> Vec<RealSleep<'a>> {
    let sleeps = |name: &str| name == BLOCKING_SLEEP || ASYNC_SLEEPS.contains(&name);
    if !module.calls.iter().any(|call| sleeps(&call.qualified)) {
        return Vec::new();
    }
    let names: HashMap<NodeKey, &str> = module
        .calls
        .iter()
        .map(|call| (expression_key(call.node), call.qualified.as_str()))
        .collect();
    let mut found = Vec::new();
    for function in functions(module) {
        let mut walk = Walk {
            names: &names,
            function: &function,
            polling_loops: Vec::new(),
            expected_errors: 0,
            found: &mut found,
        };
        walk.visit_body(&function.node.body);
    }
    found
}

/// Whether a test asks for a clock that jumps over sleeps.
pub fn has_virtual_clock(node: &StmtFunctionDef) -> bool {
    node.parameters
        .iter_non_variadic_params()
        .any(|item| VIRTUAL_CLOCKS.contains(&item.parameter.name.as_str()))
}

struct Function<'a> {
    name: String,
    scope: Scope,
    node: &'a StmtFunctionDef,
    /// Known to run as part of a test rather than only defined in the module.
    executed: bool,
}

impl<'a> Function<'a> {
    fn executed(scope: Scope, name: &str, node: &'a StmtFunctionDef) -> Self {
        Self {
            name: name.to_owned(),
            scope,
            node,
            executed: true,
        }
    }
}

fn functions<'a>(module: &TestModule<'a>) -> Vec<Function<'a>> {
    let real_time: Vec<&TestFunction<'a>> = module
        .tests
        .iter()
        .filter(|test| !has_virtual_clock(test.node))
        .collect();
    let mut found: Vec<Function<'a>> = real_time
        .iter()
        .map(|test| Function::executed(Scope::Test, &test.name, test.node))
        .collect();
    found.extend(
        module
            .fixtures
            .iter()
            .filter(|fixture| !has_virtual_clock(fixture.node))
            .map(|fixture| Function::executed(Scope::Fixture, &fixture.name, fixture.node)),
    );
    let mut seen: HashSet<usize> = module
        .tests
        .iter()
        .map(|test| test.node)
        .chain(module.fixtures.iter().map(|fixture| fixture.node))
        .map(address)
        .collect();
    for call in real_time.iter().flat_map(|test| &test.helpers) {
        let helper = &module.helpers[&call.line];
        if call.runs_directly && seen.insert(address(helper.node)) {
            found.push(Function::executed(Scope::Helper, &helper.name, helper.node));
        }
    }
    let called = module.tests.iter().flat_map(|test| &test.helpers);
    seen.extend(called.map(|call| address(module.helpers[&call.line].node)));
    // A shared helper such as `eventually` polls for tests in other files.
    for statement in &module.parsed.module().body {
        if let Stmt::FunctionDef(node) = statement
            && seen.insert(address(node))
        {
            found.push(Function {
                executed: false,
                ..Function::executed(Scope::Helper, node.name.as_str(), node)
            });
        }
    }
    found
}

fn address(node: &StmtFunctionDef) -> usize {
    std::ptr::from_ref(node).addr()
}

struct Walk<'w, 'a> {
    names: &'w HashMap<NodeKey, &'w str>,
    function: &'w Function<'a>,
    polling_loops: Vec<&'a Stmt>,
    expected_errors: usize,
    found: &'w mut Vec<RealSleep<'a>>,
}

impl<'a> Walk<'_, 'a> {
    fn name(&self, expression: &Expr) -> Option<&str> {
        self.names.get(&expression_key(expression)).copied()
    }

    fn visit_body(&mut self, body: &'a [Stmt]) {
        for statement in body {
            self.visit(TreeNode::Statement(statement));
        }
    }

    fn visit(&mut self, node: TreeNode<'a>) {
        match node {
            TreeNode::Statement(Stmt::FunctionDef(_) | Stmt::ClassDef(_))
            | TreeNode::Expression(Expr::Lambda(_)) => return,
            TreeNode::Statement(statement @ Stmt::While(item)) => {
                self.visit(TreeNode::Expression(&item.test));
                self.visit_loop(statement, &item.body, &item.orelse);
                return;
            }
            TreeNode::Statement(statement @ Stmt::For(item)) => {
                self.visit(TreeNode::Expression(&item.iter));
                self.visit_loop(statement, &item.body, &item.orelse);
                return;
            }
            TreeNode::Statement(Stmt::With(item))
                if item.items.iter().any(|entry| {
                    self.name(&entry.context_expr)
                        .is_some_and(|name| EXPECTED_ERRORS.contains(&name))
                }) =>
            {
                self.expected_errors += 1;
                self.visit_body(&item.body);
                self.expected_errors -= 1;
                return;
            }
            // An async sleep that is not awaited here stands in for a slow task.
            TreeNode::Expression(Expr::Await(item)) => {
                let operation = self
                    .name(&item.value)
                    .and_then(|name| ASYNC_SLEEPS.into_iter().find(|sleep| *sleep == name));
                self.record(&item.value, operation);
            }
            TreeNode::Expression(call @ Expr::Call(_)) => {
                let blocking = self.name(call) == Some(BLOCKING_SLEEP);
                self.record(call, blocking.then_some(BLOCKING_SLEEP));
            }
            _ => {}
        }
        for child in children(node) {
            self.visit(child);
        }
    }

    fn visit_loop(&mut self, statement: &'a Stmt, body: &'a [Stmt], orelse: &'a [Stmt]) {
        let polls = self.polls(statement);
        if polls {
            self.polling_loops.push(statement);
        }
        self.visit_body(body);
        if polls {
            self.polling_loops.pop();
        }
        self.visit_body(orelse);
    }

    fn record(&mut self, node: &'a Expr, operation: Option<&'static str>) {
        if let Expr::Call(call) = node
            && let Some(operation) = operation
            && let Some(duration) = duration(call)
        {
            self.found.push(RealSleep {
                function: self.function.name.clone(),
                scope: self.function.scope,
                node,
                operation,
                duration,
                polling_loop: self.polling_loops.last().copied(),
                blocks_test: self.function.executed && self.expected_errors == 0,
            });
        }
    }

    /// Whether a loop runs until a state changes, not for a fixed count or time.
    fn polls(&self, statement: &Stmt) -> bool {
        match statement {
            Stmt::While(node) => {
                let endless = match node.test.as_ref() {
                    Expr::BooleanLiteral(literal) => literal.value,
                    Expr::NumberLiteral(number) => !is_zero(&number.value),
                    _ => false,
                };
                let bounded = endless || counts_rounds(node) || self.only_reads_clock(&node.test);
                !bounded || leaves_early(&node.body, false, false)
            }
            Stmt::For(node) => {
                !node.is_async
                    && self
                        .name(&node.iter)
                        .is_some_and(|name| COUNTERS.contains(&name))
                    && leaves_early(&node.body, false, false)
            }
            _ => false,
        }
    }

    /// `time.monotonic() < stop`, which ends after a fixed time.
    fn only_reads_clock(&self, test: &Expr) -> bool {
        let mut calls = nodes_below(TreeNode::Expression(test))
            .into_iter()
            .filter_map(|node| match node {
                TreeNode::Expression(call @ Expr::Call(_)) => Some(self.name(call)),
                _ => None,
            })
            .peekable();
        test.is_compare_expr()
            && calls.peek().is_some()
            && calls.all(|name| name.is_some_and(|name| CLOCKS.contains(&name)))
    }
}

/// The requested time, unless the sleep only yields with a literal zero.
fn duration(call: &ExprCall) -> Option<&Expr> {
    let value = call
        .arguments
        .args
        .first()
        .or_else(|| call.arguments.keywords.first().map(|item| &item.value))?;
    let yields = matches!(value, Expr::NumberLiteral(number) if is_zero(&number.value));
    (!yields && !value.is_starred_expr()).then_some(value)
}

/// `while presses < 3:` with `presses += 1` in its body.
fn counts_rounds(node: &StmtWhile) -> bool {
    let mut names = HashSet::new();
    for item in nodes_below(TreeNode::Expression(&node.test)) {
        match item {
            TreeNode::Expression(Expr::Name(name)) => {
                names.insert(name.id.as_str());
            }
            TreeNode::Expression(
                Expr::Compare(_) | Expr::NumberLiteral(_) | Expr::BinOp(_) | Expr::UnaryOp(_),
            ) => {}
            _ => return false,
        }
    }
    node.body.iter().any(|statement| {
        matches!(statement, Stmt::AugAssign(item)
            if matches!(item.target.as_ref(), Expr::Name(name) if names.contains(name.id.as_str())))
    })
}

/// Whether a branch, or a `try` that did not fail, ends the loop before its time.
fn leaves_early(body: &[Stmt], conditional: bool, nested: bool) -> bool {
    body.iter().any(|statement| match statement {
        Stmt::Break(_) => conditional && !nested,
        Stmt::Return(_) => conditional,
        Stmt::If(node) => {
            leaves_early(&node.body, true, nested)
                || node
                    .elif_else_clauses
                    .iter()
                    .any(|clause| leaves_early(&clause.body, true, nested))
        }
        Stmt::Match(node) => node
            .cases
            .iter()
            .any(|case| leaves_early(&case.body, true, nested)),
        Stmt::Try(node) => {
            let retried = conditional || !node.handlers.is_empty();
            leaves_early(&node.body, retried, nested)
                || leaves_early(&node.orelse, retried, nested)
                || leaves_early(&node.finalbody, conditional, nested)
        }
        Stmt::With(node) => leaves_early(&node.body, conditional, nested),
        Stmt::For(node) => {
            leaves_early(&node.body, conditional, true)
                || leaves_early(&node.orelse, conditional, nested)
        }
        Stmt::While(node) => {
            leaves_early(&node.body, conditional, true)
                || leaves_early(&node.orelse, conditional, nested)
        }
        _ => false,
    })
}
