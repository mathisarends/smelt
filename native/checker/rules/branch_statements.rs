//! complexity/excess-branch-statements: `complexity/excess-branch-statements`.
use super::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::Stmt;
use ruff_text_size::{Ranged, TextRange, TextSize};
use serde_json::json;

pub const DEFAULT_LIMIT: usize = 10;
const OPTION: &str = "max_branch_statements";
const ELSE_KEYWORD: TextSize = TextSize::new(4);
const HINT: &str = "Move the branch into a function named after the case it handles, \
                    or handle the shorter case first with an early exit.";

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let limit = input
        .contracts
        .threshold(&input.source.module, OPTION, DEFAULT_LIMIT);
    let mut branches = Vec::new();
    collect(&input.parsed.module().body, false, &mut branches);
    branches
        .into_iter()
        .filter_map(|branch| {
            let count = statements(branch.body);
            if count <= limit {
                return None;
            }
            let (line, column) = input.place(branch.header.start());
            let (end_line, end_column) = input.place(branch.header.end());
            Some(input.violation(Finding {
                message: format!(
                    "Too many statements in one `{}` branch ({count} > {limit})",
                    branch.keyword
                ),
                line,
                column,
                end_line: Some(end_line),
                end_column: Some(end_column),
                expected: json!({
                    "count": count,
                    (OPTION): limit,
                    "branch": branch.keyword,
                    "automatic_rewrite": false,
                }),
                hint: HINT.to_owned(),
                fix: None,
            }))
        })
        .collect()
}

/// The body of an `if`, `elif`, `else` or `case` inside a function.
struct Branch<'a> {
    keyword: &'static str,
    header: TextRange,
    body: &'a [Stmt],
}

/// The branches in `body`, in source order; `in_function` is false at module and class level.
fn collect<'a>(body: &'a [Stmt], in_function: bool, found: &mut Vec<Branch<'a>>) {
    for statement in body {
        match statement {
            Stmt::FunctionDef(node) => collect(&node.body, true, found),
            Stmt::ClassDef(node) => collect(&node.body, false, found),
            _ => {
                if in_function {
                    found.extend(branches(statement));
                }
                for nested in nested_bodies(statement) {
                    collect(nested, in_function, found);
                }
            }
        }
    }
}

fn branches(statement: &Stmt) -> Vec<Branch<'_>> {
    match statement {
        Stmt::If(node) => {
            let first = Branch {
                keyword: "if",
                header: TextRange::new(node.start(), node.test.end()),
                body: &node.body,
            };
            let rest = node.elif_else_clauses.iter().map(|clause| {
                let (keyword, end) = match &clause.test {
                    Some(test) => ("elif", test.end()),
                    None => ("else", clause.start() + ELSE_KEYWORD),
                };
                Branch {
                    keyword,
                    header: TextRange::new(clause.start(), end),
                    body: &clause.body,
                }
            });
            std::iter::once(first).chain(rest).collect()
        }
        Stmt::Match(node) => node
            .cases
            .iter()
            .map(|case| {
                let end = case
                    .guard
                    .as_deref()
                    .map_or_else(|| case.pattern.end(), Ranged::end);
                Branch {
                    keyword: "case",
                    header: TextRange::new(case.start(), end),
                    body: &case.body,
                }
            })
            .collect(),
        _ => Vec::new(),
    }
}

/// Every statement in `body` and in the compound statements it contains.
///
/// A nested function or class is one statement.
fn statements(body: &[Stmt]) -> usize {
    body.iter()
        .map(|statement| {
            let nested: usize = nested_bodies(statement).into_iter().map(statements).sum();
            nested + 1
        })
        .sum()
}

/// The statement lists a compound statement holds; none for a definition.
fn nested_bodies(statement: &Stmt) -> Vec<&[Stmt]> {
    match statement {
        Stmt::If(node) => std::iter::once(node.body.as_slice())
            .chain(
                node.elif_else_clauses
                    .iter()
                    .map(|clause| clause.body.as_slice()),
            )
            .collect(),
        Stmt::Match(node) => node.cases.iter().map(|case| case.body.as_slice()).collect(),
        Stmt::For(node) => vec![&node.body, &node.orelse],
        Stmt::While(node) => vec![&node.body, &node.orelse],
        Stmt::With(node) => vec![&node.body],
        Stmt::Try(node) => std::iter::once(node.body.as_slice())
            .chain(node.handlers.iter().map(|handler| {
                let ruff_python_ast::ExceptHandler::ExceptHandler(handler) = handler;
                handler.body.as_slice()
            }))
            .chain([node.orelse.as_slice(), node.finalbody.as_slice()])
            .collect(),
        _ => Vec::new(),
    }
}
