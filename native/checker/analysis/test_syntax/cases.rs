//! Narrow candidates for independent literal test cases, never lifecycle replay,
//! and branches of a parametrized test that depend only on its parameters.
use super::outcomes::Evidence;
use super::{TestFunction, TestModule};
use crate::checker::analysis::nodes::is_constant;
use crate::checker::analysis::walk::{TreeNode, children, nodes_below};
use ruff_python_ast::{Expr, ExprContext, ExprList, ExprTuple, Stmt, StmtFor};
use ruff_text_size::{Ranged, TextRange};
use std::collections::{BTreeSet, HashSet};

const MIN_CASES: usize = 2;
const MAX_CASES: usize = 12;

pub fn independent_case_loops<'a>(test: &TestFunction<'a>) -> Vec<&'a StmtFor> {
    literal_loops(test, is_literal)
        .filter(|node| independent_body(node))
        .collect()
}

/// The top-level loops of a test over a few cases that `literal` accepts.
pub fn literal_loops<'t, 'a>(
    test: &'t TestFunction<'a>,
    literal: fn(&Expr) -> bool,
) -> impl Iterator<Item = &'a StmtFor> + use<'t, 'a> {
    test.node
        .body
        .iter()
        .filter_map(|statement| match statement {
            Stmt::For(node) if !node.is_async && node.orelse.is_empty() => Some(node),
            _ => None,
        })
        .filter(move |node| {
            let cases = match node.iter.as_ref() {
                Expr::List(item) => &item.elts,
                Expr::Tuple(item) => &item.elts,
                _ => return false,
            };
            (MIN_CASES..=MAX_CASES).contains(&cases.len()) && cases.iter().all(literal)
        })
}

fn is_literal(node: &Expr) -> bool {
    match node {
        Expr::List(item) => item.elts.iter().all(is_literal),
        Expr::Tuple(item) => item.elts.iter().all(is_literal),
        // A `**` entry has no key node, so only its value counts.
        Expr::Dict(item) => item
            .items
            .iter()
            .all(|entry| entry.key.as_ref().is_none_or(is_literal) && is_literal(&entry.value)),
        other => is_constant(other),
    }
}

fn independent_body(loop_node: &StmtFor) -> bool {
    let mut assigned: HashSet<&str> = nodes_below(TreeNode::Expression(&loop_node.target))
        .into_iter()
        .filter_map(|node| match node {
            TreeNode::Expression(Expr::Name(name)) => Some(name.id.as_str()),
            _ => None,
        })
        .collect();
    let locals_in_loop: HashSet<&str> = loop_node
        .body
        .iter()
        .flat_map(|statement| nodes_below(TreeNode::Statement(statement)))
        .filter_map(|node| match node {
            TreeNode::Expression(Expr::Name(name)) if name.ctx == ExprContext::Store => {
                Some(name.id.as_str())
            }
            _ => None,
        })
        .collect();
    let (mut action, mut assertion) = (false, false);
    for statement in &loop_node.body {
        let (targets, value): (&[Expr], Option<&Expr>) = match statement {
            Stmt::Assign(item) => (&item.targets, Some(&item.value)),
            Stmt::AnnAssign(item) => (
                std::slice::from_ref(item.target.as_ref()),
                item.value.as_deref(),
            ),
            Stmt::Assert(item) => (&[], Some(&item.test)),
            _ => return false,
        };
        if targets.iter().any(|target| !target.is_name_expr()) {
            return false;
        }
        let Some(value) = value else {
            return false;
        };
        let nodes = nodes_below(TreeNode::Expression(value));
        for child in &nodes {
            let TreeNode::Expression(expression) = child else {
                continue;
            };
            match expression {
                Expr::Name(name)
                    if name.ctx == ExprContext::Load
                        && locals_in_loop.contains(name.id.as_str())
                        && !assigned.contains(name.id.as_str()) =>
                {
                    return false;
                }
                Expr::Call(call) => {
                    // A method on pre-existing state can participate in replay/handoff.
                    if let Expr::Attribute(function) = call.func.as_ref() {
                        let known = matches!(function.value.as_ref(), Expr::Name(receiver)
                            if assigned.contains(receiver.id.as_str()));
                        if !known {
                            return false;
                        }
                    }
                }
                _ => {}
            }
        }
        assertion |= matches!(statement, Stmt::Assert(_));
        action |= nodes
            .iter()
            .any(|child| matches!(child, TreeNode::Expression(Expr::Call(_))));
        assigned.extend(
            targets
                .iter()
                .filter_map(Expr::as_name_expr)
                .map(|name| name.id.as_str()),
        );
    }
    action && assertion
}

/// An `if` or `match` of a parametrized test whose condition reads only its parameters.
pub struct ParameterBranch<'a> {
    pub statement: &'a Stmt,
    pub parameters: BTreeSet<&'a str>,
    /// A recognized outcome check runs only inside this statement.
    pub guards_outcome: bool,
}

/// The parameter-dependent branches of a test, outermost first and in source order.
pub fn parameter_branches<'a>(
    test: &TestFunction<'a>,
    module: &TestModule<'a>,
    assertion_helpers: &[String],
) -> Vec<ParameterBranch<'a>> {
    let mut names = parametrized_names(test);
    for node in nodes_below(TreeNode::Statement(test.statement)) {
        if let TreeNode::Expression(Expr::Name(name)) = node
            && name.ctx != ExprContext::Load
        {
            names.remove(name.id.as_str());
        }
    }
    if names.is_empty() {
        return Vec::new();
    }
    let mut branches = Vec::new();
    for statement in &test.node.body {
        collect_branches(statement, &names, &mut branches);
    }
    if branches.is_empty() {
        return branches;
    }
    let outcomes: Vec<TextRange> = test
        .outcome_evidence(module, assertion_helpers)
        .into_iter()
        .map(|evidence| match evidence {
            Evidence::Assert(statement) => statement.range(),
            Evidence::Call(call) => call.range(),
        })
        .collect();
    for branch in &mut branches {
        let guarded = branch.statement.range();
        branch.guards_outcome = outcomes.iter().any(|item| guarded.contains_range(*item));
    }
    branches
}

/// Direct `pytest.mark.parametrize` argument names that the test also declares.
pub fn parametrized_names<'a>(test: &TestFunction<'a>) -> HashSet<&'a str> {
    let declared: HashSet<&str> = test
        .node
        .parameters
        .iter_non_variadic_params()
        .map(|item| item.parameter.name.as_str())
        .collect();
    let mut names = HashSet::new();
    for decorator in &test.node.decorator_list {
        let Expr::Call(call) = &decorator.expression else {
            continue;
        };
        if test.call_name(&decorator.expression) != Some("pytest.mark.parametrize") {
            continue;
        }
        let keyword = |name: &str| {
            call.arguments
                .keywords
                .iter()
                .find(|item| item.arg.as_ref().is_some_and(|arg| arg == name))
                .map(|item| &item.value)
        };
        // An indirect parameter reaches the test as its fixture's value.
        if keyword("indirect")
            .is_some_and(|value| !matches!(value, Expr::BooleanLiteral(flag) if !flag.value))
        {
            continue;
        }
        let Some(argnames) = call.arguments.args.first().or_else(|| keyword("argnames")) else {
            continue;
        };
        match argnames {
            Expr::StringLiteral(text) => names.extend(
                text.value
                    .to_str()
                    .split(',')
                    .map(str::trim)
                    .filter(|name| !name.is_empty()),
            ),
            Expr::List(ExprList { elts, .. }) | Expr::Tuple(ExprTuple { elts, .. }) => {
                names.extend(elts.iter().filter_map(|item| match item {
                    Expr::StringLiteral(text) => Some(text.value.to_str()),
                    _ => None,
                }));
            }
            _ => {}
        }
    }
    names.retain(|name| declared.contains(name));
    names
}

fn collect_branches<'a>(
    statement: &'a Stmt,
    names: &HashSet<&'a str>,
    found: &mut Vec<ParameterBranch<'a>>,
) {
    let condition = match statement {
        Stmt::If(node) => Some(node.test.as_ref()),
        Stmt::Match(node) => Some(node.subject.as_ref()),
        // A nested definition has its own parameters and runs on its own terms.
        Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
        _ => None,
    };
    if let Some(parameters) = condition.and_then(|test| parameters_read(test, names)) {
        found.push(ParameterBranch {
            statement,
            parameters,
            guards_outcome: false,
        });
        return;
    }
    for child in children(TreeNode::Statement(statement)) {
        collect_nested(child, names, found);
    }
}

fn collect_nested<'a>(
    node: TreeNode<'a>,
    names: &HashSet<&'a str>,
    found: &mut Vec<ParameterBranch<'a>>,
) {
    match node {
        TreeNode::Statement(statement) => collect_branches(statement, names, found),
        TreeNode::Expression(_) | TreeNode::Pattern(_) | TreeNode::Parameters(_) => {}
        other => {
            for child in children(other) {
                collect_nested(child, names, found);
            }
        }
    }
}

/// The parameters a condition reads, when it reads no other name.
fn parameters_read<'a>(condition: &'a Expr, names: &HashSet<&'a str>) -> Option<BTreeSet<&'a str>> {
    let mut read = BTreeSet::new();
    for node in nodes_below(TreeNode::Expression(condition)) {
        if let TreeNode::Expression(Expr::Name(name)) = node {
            if !names.contains(name.id.as_str()) {
                return None;
            }
            read.insert(name.id.as_str());
        }
    }
    (!read.is_empty()).then_some(read)
}
