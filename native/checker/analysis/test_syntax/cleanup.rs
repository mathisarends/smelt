//! Cleanup a test body runs in the `finally` block of its own `try` statement.
use super::TestFunction;
use crate::checker::analysis::walk::{TreeNode, children};
use ruff_python_ast::{Expr, Stmt, StmtTry};

/// The outermost `try` statements of a test whose `finally` block cleans up.
pub fn inline_cleanups<'a>(test: &TestFunction<'a>) -> Vec<&'a StmtTry> {
    let mut found = Vec::new();
    for statement in &test.node.body {
        collect(statement, &mut found);
    }
    found
}

fn collect<'a>(statement: &'a Stmt, found: &mut Vec<&'a StmtTry>) {
    match statement {
        // A nested definition is a helper with its own lifecycle.
        Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
        Stmt::Try(node) if cleans_up(node) => {
            found.push(node);
            return;
        }
        _ => {}
    }
    for child in children(TreeNode::Statement(statement)) {
        collect_nested(child, found);
    }
}

fn collect_nested<'a>(node: TreeNode<'a>, found: &mut Vec<&'a StmtTry>) {
    match node {
        TreeNode::Statement(statement) => collect(statement, found),
        TreeNode::Expression(_) | TreeNode::Pattern(_) | TreeNode::Parameters(_) => {}
        other => {
            for child in children(other) {
                collect_nested(child, found);
            }
        }
    }
}

/// A `finally` block that acts, and checks nothing: an assertion there is part
/// of the scenario, and a block of `pass` cleans nothing.
fn cleans_up(node: &StmtTry) -> bool {
    let mut acts = false;
    for statement in &node.finalbody {
        match statement {
            Stmt::Assert(_) => return false,
            Stmt::Pass(_) => {}
            Stmt::Expr(item) if is_placeholder(&item.value) => {}
            _ => acts = true,
        }
    }
    acts
}

fn is_placeholder(value: &Expr) -> bool {
    matches!(value, Expr::EllipsisLiteral(_))
}
