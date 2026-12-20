use super::TestFunction;
use crate::checker::analysis::nodes::is_constant;
use ruff_python_ast::{CmpOp, Expr, Stmt, UnaryOp};
use ruff_text_size::{Ranged, TextSize};

pub fn opaque_assertions(
    test: &TestFunction<'_>,
) -> impl Iterator<Item = (TextSize, &'static str)> {
    test.assertions.iter().filter_map(|statement| {
        let Stmt::Assert(assertion) = statement else {
            return None;
        };
        if assertion.msg.is_some() {
            return None;
        }
        let (expr, kind) = match assertion.test.as_ref() {
            Expr::UnaryOp(node) if node.op == UnaryOp::Not => (node.operand.as_ref(), "not_any"),
            expr => (expr, "any"),
        };
        let Expr::Call(call) = expr else {
            return None;
        };
        let [Expr::Generator(generator)] = &*call.arguments.args else {
            return None;
        };
        if !call.arguments.keywords.is_empty() || test.call_name(expr) != Some("builtins.any") {
            return None;
        }
        let [clause] = &*generator.generators else {
            return None;
        };
        if clause.is_async || !clause.ifs.is_empty() || root(&clause.iter).is_none() {
            return None;
        }
        let target = clause.target.as_name_expr()?.id.as_str();
        let comparison = generator.elt.as_compare_expr()?;
        let ([CmpOp::Eq], [right]) = (&*comparison.ops, comparison.comparators()) else {
            return None;
        };
        let left = comparison.first_operand();
        (matches!(left, Expr::Attribute(_) | Expr::Subscript(_))
            && root(left) == Some(target)
            && (is_constant(right) || root(right).is_some_and(|name| name != target)))
        .then_some((assertion.start(), kind))
    })
}

fn root(mut expr: &Expr) -> Option<&str> {
    loop {
        expr = match expr {
            Expr::Name(name) => return Some(name.id.as_str()),
            Expr::Attribute(attr) => &attr.value,
            Expr::Subscript(item) if is_constant(&item.slice) => &item.value,
            _ => return None,
        };
    }
}
