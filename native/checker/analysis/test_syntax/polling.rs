//! Loops that only yield to the event loop until a state changes.
use super::{TestCall, TestFunction};
use crate::checker::analysis::walk::TreeNode;
use ruff_python_ast::{CmpOp, Expr, Stmt, StmtWhile};

/// The loop of `while not job.finished: await asyncio.sleep(0)`, given its `sleep` call.
pub fn polling_loop<'a>(call: &TestCall<'a>, test: &TestFunction<'a>) -> Option<&'a StmtWhile> {
    if call.qualified != "asyncio.sleep" || !fixed_interval(call.node) {
        return None;
    }
    let awaited = test
        .parent(TreeNode::Expression(call.node))
        .filter(|parent| matches!(parent, TreeNode::Expression(Expr::Await(_))))?;
    let statement = test.parent(awaited)?;
    let TreeNode::Statement(Stmt::While(node)) = test.parent(statement)? else {
        return None;
    };
    (matches!(statement, TreeNode::Statement(Stmt::Expr(_)))
        && node.body.len() == 1
        && node.orelse.is_empty()
        && waits_for_state(&node.test, test))
    .then_some(node)
}

fn fixed_interval(node: &Expr) -> bool {
    let Expr::Call(call) = node else {
        return false;
    };
    let delay = match (&*call.arguments.args, &*call.arguments.keywords) {
        ([delay], []) => delay,
        ([], [keyword]) if keyword.arg.as_ref().is_some_and(|name| name == "delay") => {
            &keyword.value
        }
        _ => return false,
    };
    matches!(delay, Expr::NumberLiteral(_))
}

/// A state read or a negated predicate without arguments.
///
/// An ordering against anything but a literal can be a deadline, and a call can read a
/// clock or consume an iterator.
fn waits_for_state(condition: &Expr, test: &TestFunction<'_>) -> bool {
    match condition {
        Expr::UnaryOp(item) => {
            item.op.is_not()
                && (waits_for_state(&item.operand, test)
                    || matches!(item.operand.as_ref(), Expr::Call(call)
                    if call.arguments.args.is_empty()
                        && call.arguments.keywords.is_empty()
                        && matches!(call.func.as_ref(), Expr::Name(_) | Expr::Attribute(_))))
        }
        Expr::BoolOp(item) => item.values.iter().all(|value| waits_for_state(value, test)),
        Expr::Compare(item) => {
            let ([operator], sides) = (&*item.ops, &item.operands) else {
                return false;
            };
            let literals = sides.iter().filter(|side| side.is_literal_expr()).count();
            let ordered = matches!(operator, CmpOp::Lt | CmpOp::LtE | CmpOp::Gt | CmpOp::GtE);
            literals < 2
                && (!ordered || literals == 1)
                && sides
                    .iter()
                    .all(|side| side.is_literal_expr() || reads_state(side, test))
        }
        other => reads_state(other, test),
    }
}

/// A name, an attribute or item of one, or the length of either.
fn reads_state(node: &Expr, test: &TestFunction<'_>) -> bool {
    match node {
        Expr::Name(_) => true,
        Expr::Attribute(item) => reads_state(&item.value, test),
        Expr::Subscript(item) => {
            reads_state(&item.value, test)
                && (item.slice.is_literal_expr() || reads_state(&item.slice, test))
        }
        Expr::Call(call) => {
            matches!(call.func.as_ref(), Expr::Name(name) if name.id == "len")
                && test.call_name(node).is_none()
                && call.arguments.keywords.is_empty()
                && matches!(&*call.arguments.args, [value] if reads_state(value, test))
        }
        _ => false,
    }
}
