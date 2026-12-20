//! `with pytest.raises(...)` blocks that can stand as a test case of their own.
use super::cases::literal_loops;
use super::parametrization::parametrized_names;
use super::{TestCall, TestFunction};
use crate::checker::analysis::nodes::{has_docstring, is_literal};
use crate::checker::analysis::walk::{TreeNode, nodes_below};
use ruff_python_ast::comparable::ComparableExpr;
use ruff_python_ast::{
    Expr, ExprCall, ExprContext, InterpolatedStringElement, Stmt, StmtFor, StmtWith,
};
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

/// A literal loop that expects one exception per case.
pub struct ExceptionLoop<'a> {
    pub node: &'a StmtFor,
    pub case: ExceptionCase<'a>,
    /// The test does nothing besides this loop.
    pub standalone: bool,
}

/// The literal loops whose whole body is one exception case that reads the loop variable.
pub fn exception_case_loops<'a>(test: &TestFunction<'a>) -> Vec<ExceptionLoop<'a>> {
    let body = &test.node.body[usize::from(has_docstring(&test.node.body))..];
    let mut parameters = parametrized_names(test, false);
    parameters.retain(|name| !rebinds(test, name));
    literal_loops(test, is_literal)
        .filter_map(|node| {
            let [statement] = node.body.as_slice() else {
                return None;
            };
            let targets = names_in(&node.target);
            let names = &parameters | &targets;
            let case = exception_case(statement, test, &names)?;
            (!targets.is_disjoint(&names_in(case.action))).then_some(ExceptionLoop {
                node,
                case,
                standalone: body.len() == 1,
            })
        })
        .collect()
}

fn rebinds(test: &TestFunction<'_>, name: &str) -> bool {
    nodes_below(TreeNode::Statement(test.statement))
        .into_iter()
        .any(|node| {
            matches!(node, TreeNode::Expression(Expr::Name(item))
                if item.id == name && item.ctx != ExprContext::Load)
        })
}

fn names_in(node: &Expr) -> HashSet<&str> {
    nodes_below(TreeNode::Expression(node))
        .into_iter()
        .filter_map(|child| match child {
            TreeNode::Expression(Expr::Name(name)) => Some(name.id.as_str()),
            _ => None,
        })
        .collect()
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
