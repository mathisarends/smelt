//! Literal expectations selected by a test's own unchanged parameters.
use super::TestFunction;
use super::cases::parameters_read;
use super::parametrization::{parametrized_names, scalar};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::dump::dump_expr;
use crate::checker::analysis::walk::{TreeNode, nodes_below};
use ruff_python_ast::{CmpOp, Expr, ExprContext, Stmt};
use ruff_text_size::{Ranged, TextSize};
use std::collections::{BTreeSet, HashMap};

pub struct ConditionalExpectation<'a> {
    pub offset: TextSize,
    pub parameters: BTreeSet<&'a str>,
}

pub fn conditional_expectations<'a>(
    test: &TestFunction<'a>,
    source: &str,
) -> Vec<ConditionalExpectation<'a>> {
    let mut names = parametrized_names(test, true);
    if names.is_empty() {
        return Vec::new();
    }
    let body = &test.node.body;
    let bindings = BindingCounts::of_statements(body);
    names.retain(|name| bindings.get(name) == 0);
    if names.is_empty() {
        return Vec::new();
    }

    // Only an earlier assignment in the same straight-line suite dominates
    // the comparison. Count reads in nested scopes and actions as escapes.
    let mut locals = HashMap::new();
    let mut found = Vec::new();
    for statement in body {
        if let Stmt::Assign(assign) = statement
            && let [Expr::Name(target)] = assign.targets.as_slice()
            && assign.value.is_if_expr()
            && bindings.get(target.id.as_str()) == 1
            && !test
                .node
                .parameters
                .iter_non_variadic_params()
                .any(|item| item.parameter.name.as_str() == target.id.as_str())
            && single_read(body, target.id.as_str())
        {
            locals.insert(target.id.as_str(), assign.value.as_ref());
        }
        let Stmt::Assert(assertion) = statement else {
            continue;
        };
        let Expr::Compare(compare) = assertion.test.as_ref() else {
            continue;
        };
        let ([op], [right]) = (&*compare.ops, compare.comparators()) else {
            continue;
        };
        let expected = match right {
            Expr::Name(name) => locals.get(name.id.as_str()).copied().unwrap_or(right),
            _ => right,
        };
        let Expr::If(choice) = expected else { continue };
        if !valid_arm(*op, &choice.body)
            || !valid_arm(*op, &choice.orelse)
            || dump_expr(source, &choice.body) == dump_expr(source, &choice.orelse)
            || !simple_condition(&choice.test)
        {
            continue;
        }
        if let Some(parameters) = parameters_read(&choice.test, &names) {
            found.push(ConditionalExpectation {
                offset: choice.start(),
                parameters,
            });
        }
    }
    found.sort_by_key(|item| item.offset);
    found
}

fn valid_arm(op: CmpOp, expr: &Expr) -> bool {
    match op {
        CmpOp::Eq => scalar(expr),
        CmpOp::Is => matches!(expr, Expr::NoneLiteral(_) | Expr::BooleanLiteral(_)),
        _ => false,
    }
}

fn simple_condition(condition: &Expr) -> bool {
    nodes_below(TreeNode::Expression(condition))
        .into_iter()
        .all(|node| match node {
            TreeNode::Expression(expr) => {
                matches!(
                    expr,
                    Expr::Name(_) | Expr::Compare(_) | Expr::BoolOp(_) | Expr::UnaryOp(_)
                ) || scalar(expr)
            }
            _ => true,
        })
}

fn single_read(body: &[Stmt], name: &str) -> bool {
    body.iter().flat_map(|stmt| nodes_below(TreeNode::Statement(stmt))).filter(|node| {
        matches!(node, TreeNode::Expression(Expr::Name(item)) if item.id.as_str() == name && item.ctx == ExprContext::Load)
    }).take(2).count() == 1
}
