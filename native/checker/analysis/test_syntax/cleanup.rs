//! Cleanup a test body runs in the `finally` block of its own `try` statement.
use super::TestFunction;
use crate::checker::analysis::walk::{TreeNode, children};
use ruff_python_ast::{Expr, Stmt, StmtTry};
use ruff_text_size::Ranged;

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
