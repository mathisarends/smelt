//! `with pytest.raises(...)` blocks that can stand as a test case of their own.
use super::parametrization::parametrized_names;
use super::{TestCall, TestFunction};
use crate::checker::analysis::nodes::has_docstring;
use ruff_python_ast::comparable::ComparableExpr;
use ruff_python_ast::{Expr, ExprCall, InterpolatedStringElement, Stmt, StmtWith};
use std::collections::HashSet;

const MIN_CASES: usize = 2;

/// One expected exception and the only call that can raise it.
pub struct ExceptionCase<'a> {
    pub block: &'a StmtWith,
    pub action: &'a Expr,
    /// The qualified function, constructor or class method the action calls.
    pub target: String,
}

/// The cases of a test that does nothing but expect exceptions one after another.
///
/// Empty when two actions are equal, because a repeated action checks what the first
/// rejection left behind.
pub fn bundled_exceptions<'a>(test: &TestFunction<'a>) -> Vec<ExceptionCase<'a>> {
    let body = &test.node.body[usize::from(has_docstring(&test.node.body))..];
    if body.len() < MIN_CASES {
        return Vec::new();
    }
    let parameters = parametrized_names(test, false);
    let cases: Option<Vec<ExceptionCase<'a>>> = body
        .iter()
        .map(|statement| exception_case(statement, test, &parameters))
        .collect();
    cases
        .filter(|cases| {
            cases.iter().enumerate().all(|(index, case)| {
                let action = ComparableExpr::from(case.action);
                cases[..index]
                    .iter()
                    .all(|earlier| ComparableExpr::from(earlier.action) != action)
            })
        })
        .unwrap_or_default()
}

/// A block with one fresh call: a known target, and arguments that nothing else holds.
pub fn exception_case<'a>(
    statement: &'a Stmt,
    test: &TestFunction<'a>,
    names: &HashSet<&str>,
) -> Option<ExceptionCase<'a>> {
    let Stmt::With(block) = statement else {
        return None;
    };
    let [item] = block.items.as_slice() else {
        return None;
    };
    if block.is_async
        || item.optional_vars.is_some()
        || test.call_name(&item.context_expr) != Some("pytest.raises")
    {
        return None;
    }
    let [Stmt::Expr(only)] = block.body.as_slice() else {
        return None;
    };
    let action = match only.value.as_ref() {
        Expr::Await(awaited) => awaited.value.as_ref(),
        value => value,
    };
    let target = fresh_call(action, test, names)?;
    Some(ExceptionCase {
        block,
        action,
        target: target.qualified.clone(),
    })
}

fn fresh_call<'t, 'a>(
    expression: &Expr,
    test: &'t TestFunction<'a>,
    names: &HashSet<&str>,
) -> Option<&'t TestCall<'a>> {
    let Expr::Call(ExprCall { arguments, .. }) = expression else {
        return None;
    };
    let call = test.call(expression).filter(|call| call.without_receiver)?;
    let fresh = arguments
        .args
        .iter()
        .all(|item| is_fresh(item, test, names))
        && arguments
            .keywords
            .iter()
            .all(|item| is_fresh(&item.value, test, names));
    fresh.then_some(call)
}

/// Whether a value is built here from literals, `names` and other fresh calls.
fn is_fresh(node: &Expr, test: &TestFunction<'_>, names: &HashSet<&str>) -> bool {
    let fresh = |item: &Expr| is_fresh(item, test, names);
    match node {
        Expr::Name(name) => names.contains(name.id.as_str()),
        Expr::Call(_) => fresh_call(node, test, names).is_some(),
        Expr::List(item) => item.elts.iter().all(fresh),
        Expr::Tuple(item) => item.elts.iter().all(fresh),
        Expr::Set(item) => item.elts.iter().all(fresh),
        Expr::Dict(item) => item
            .items
            .iter()
            .all(|entry| entry.key.as_ref().is_none_or(fresh) && fresh(&entry.value)),
        Expr::Starred(item) => fresh(&item.value),
        Expr::UnaryOp(item) => fresh(&item.operand),
        Expr::BinOp(item) => fresh(&item.left) && fresh(&item.right),
        Expr::FString(item) => item.value.elements().all(|element| match element {
            InterpolatedStringElement::Literal(_) => true,
            InterpolatedStringElement::Interpolation(part) => {
                part.format_spec.is_none() && fresh(&part.expression)
            }
        }),
        other => other.is_literal_expr(),
    }
}
