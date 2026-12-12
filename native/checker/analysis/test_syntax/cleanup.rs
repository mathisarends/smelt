//! Cleanup a test body runs in the `finally` block of its own `try` statement.
use super::TestFunction;
use crate::checker::analysis::bindings::{BindingCounts, dotted_name};
use crate::checker::analysis::walk::{TreeNode, children};
use ruff_python_ast::{Expr, Stmt, StmtTry};
use ruff_text_size::Ranged;
use std::collections::BTreeMap;

/// The outermost `try` statements of a test whose `finally` block cleans up.
pub fn inline_cleanups<'a>(test: &TestFunction<'a>) -> Vec<&'a StmtTry> {
    let mut found = Vec::new();
    for statement in &test.node.body {
        collect(statement, &test.assertions, &mut found);
    }
    found
}

fn collect<'a>(statement: &'a Stmt, assertions: &[&Stmt], found: &mut Vec<&'a StmtTry>) {
    match statement {
        // A nested definition is a helper with its own lifecycle.
        Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
        Stmt::Try(node) if cleans_up(node, assertions) => {
            found.push(node);
            return;
        }
        _ => {}
    }
    for child in children(TreeNode::Statement(statement)) {
        collect_nested(child, assertions, found);
    }
}

fn collect_nested<'a>(node: TreeNode<'a>, assertions: &[&Stmt], found: &mut Vec<&'a StmtTry>) {
    match node {
        TreeNode::Statement(statement) => collect(statement, assertions, found),
        TreeNode::Expression(_) | TreeNode::Pattern(_) | TreeNode::Parameters(_) => {}
        other => {
            for child in children(other) {
                collect_nested(child, assertions, found);
            }
        }
    }
}

/// A `finally` block that acts, and checks nothing: an assertion there is part
/// of the scenario, and a block of `pass` cleans nothing.
fn cleans_up(node: &StmtTry, assertions: &[&Stmt]) -> bool {
    let Some(first) = node.finalbody.first() else {
        return false;
    };
    let body = first.start()..node.end();
    if assertions
        .iter()
        .any(|assertion| body.contains(&assertion.start()))
    {
        return false;
    }
    node.finalbody.iter().any(|statement| match statement {
        Stmt::Pass(_) => false,
        Stmt::Expr(item) => !matches!(item.value.as_ref(), Expr::EllipsisLiteral(_)),
        _ => true,
    })
}

#[derive(PartialEq, Eq, PartialOrd, Ord)]
pub struct Lifecycle {
    pub factory: String,
    pub method: String,
    pub await_factory: bool,
    pub await_cleanup: bool,
}

pub struct Repetition<'a> {
    pub lifecycle: Lifecycle,
    pub tests: Vec<&'a TestFunction<'a>>,
}

/// Group by the operation, not the local variable spelling. Keep the first
/// group in source order as the anchor of the module-level review.
pub fn repeated_cleanup<'a>(tests: &'a [TestFunction<'a>], minimum: usize) -> Vec<Repetition<'a>> {
    let mut groups = BTreeMap::<Lifecycle, Vec<_>>::new();
    for test in tests {
        if let Some(frame) = lifecycle(test) {
            groups.entry(frame).or_default().push(test);
        }
    }
    let mut repeated: Vec<_> = groups
        .into_iter()
        .filter(|(_, tests)| tests.len() >= minimum)
        .map(|(lifecycle, tests)| Repetition { lifecycle, tests })
        .collect();
    repeated.sort_by_key(|group| group.tests[0].node.start());
    repeated
}

fn lifecycle(test: &TestFunction<'_>) -> Option<Lifecycle> {
    let (Stmt::Try(frame), setup) = test.node.body.split_last()? else {
        return None;
    };
    let [Stmt::Expr(cleanup)] = frame.finalbody.as_slice() else {
        return None;
    };
    if !frame.handlers.is_empty() || !frame.orelse.is_empty() {
        return None;
    }
    let (release, await_cleanup) = unwrapped(&cleanup.value);
    let call = release.as_call_expr()?;
    let method = call.func.as_attribute_expr()?;
    if !call.arguments.args.is_empty()
        || !call.arguments.keywords.is_empty()
        || !matches!(
            method.attr.as_str(),
            "close"
                | "aclose"
                | "cancel"
                | "dispose"
                | "stop"
                | "shutdown"
                | "release"
                | "cleanup"
                | "disconnect"
                | "terminate"
                | "unlink"
                | "reset"
                | "set"
        )
    {
        return None;
    }
    let receiver = method.value.as_name_expr()?.id.as_str();
    if BindingCounts::of_statements([test.statement]).get(receiver) != 1 {
        return None;
    }
    for statement in setup {
        let (target, value) = match statement {
            Stmt::Assign(node) if node.targets.len() == 1 => {
                (&node.targets[0], node.value.as_ref())
            }
            Stmt::AnnAssign(node) if node.value.is_some() => {
                (node.target.as_ref(), node.value.as_deref()?)
            }
            _ => continue,
        };
        if !target
            .as_name_expr()
            .is_some_and(|name| name.id.as_str() == receiver)
        {
            continue;
        }
        let (creation, await_factory) = unwrapped(value);
        let factory = creation.as_call_expr()?;
        let name = test
            .call_name(creation)
            .map(str::to_owned)
            .or_else(|| dotted_name(&factory.func))?;
        return Some(Lifecycle {
            factory: name,
            method: method.attr.to_string(),
            await_factory,
            await_cleanup,
        });
    }
    None
}

fn unwrapped(value: &Expr) -> (&Expr, bool) {
    match value {
        Expr::Await(node) => (&node.value, true),
        _ => (value, false),
    }
}
