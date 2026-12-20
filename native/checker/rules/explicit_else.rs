//! A final bare return separates two alternative actions.
use super::{Finding, RuleInput};
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for statement in walk_statements(input.parsed.module()) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        let [.., Stmt::If(branch), second] = function.body.as_slice() else {
            continue;
        };
        let [first, Stmt::Return(exit)] = branch.body.as_slice() else {
            continue;
        };
        if !branch.elif_else_clauses.is_empty()
            || exit.value.is_some()
            || !action(first)
            || !action(second)
        {
            continue;
        }
        let (line, column) = input.place(branch.start());
        let (return_line, return_column) = input.place(exit.start());
        let (action_line, action_column) = input.place(second.start());
        found.push(input.violation(Finding {
            message: "A bare return separates the two final actions of this function".to_owned(),
            line,
            column,
            end_line: None,
            end_column: None,
            expected: json!({
                "return": {"line": return_line, "column": return_column},
                "following_action": {"line": action_line, "column": action_column},
            }),
            hint:
                "Use an explicit else for the second action and remove the bare return.".to_owned(),
            fix: None,
        }));
    }
    found
}

fn action(statement: &Stmt) -> bool {
    let Stmt::Expr(node) = statement else {
        return false;
    };
    match node.value.as_ref() {
        Expr::Call(_) => true,
        Expr::Await(awaited) => matches!(*awaited.value, Expr::Call(_)),
        _ => false,
    }
}
