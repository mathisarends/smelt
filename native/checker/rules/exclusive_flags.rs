//! A literal rejection of one combination, independent of the flags' names.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{BindingCounts, qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::violation::Violation;
use ruff_python_ast::{BoolOp, Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashSet;

fn rejected_pair(statement: &Stmt) -> Option<(&str, &str)> {
    let Stmt::If(guard) = statement else {
        return None;
    };
    if !guard.elif_else_clauses.is_empty()
        || !matches!(guard.body.as_slice(), [Stmt::Raise(raise)] if raise.exc.is_some())
    {
        return None;
    }
    let Expr::BoolOp(test) = guard.test.as_ref() else {
        return None;
    };
    let [Expr::Name(a), Expr::Name(b)] = test.values.as_slice() else {
        return None;
    };
    if test.op != BoolOp::And || a.id == b.id {
        return None;
    }
    Some((a.id.as_str(), b.id.as_str()))
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let bindings = unshadowed_bindings(&input.parsed.text.text, module, &["bool"]);
    let mut found = Vec::new();
    for statement in walk_statements(module) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        let params = &function.parameters;
        let flags: HashSet<_> = params
            .posonlyargs
            .iter()
            .chain(&params.args)
            .chain(&params.kwonlyargs)
            .filter_map(|item| {
                let annotation = item.parameter.annotation.as_deref()?;
                (qualified_name(annotation, &bindings).as_deref() == Some("builtins.bool"))
                    .then_some(item.parameter.name.as_str())
            })
            .collect();
        if flags.len() < 2 {
            continue;
        }
        let counts = BindingCounts::direct_of_statements([statement]);
        let mut seen = HashSet::new();
        for guard in &function.body {
            let Some((a, b)) = rejected_pair(guard) else {
                continue;
            };
            if !flags.contains(a)
                || !flags.contains(b)
                || counts.get(a) != 1
                || counts.get(b) != 1
                || !seen.insert((a.min(b), a.max(b)))
            {
                continue;
            }
            let (line, column) = input.place(guard.start());
            let definition_line = input.place(function.start()).0;
            found.push(
                input.violation(Finding {
                    message: format!("{} rejects {a}=True and {b}=True together", function.name),
                    line,
                    column,
                    end_line: None,
                    end_column: None,
                    expected: json!({
                        "parameters": [a, b],
                        "function": function.name.as_str(),
                        "definition_line": definition_line,
                        "guard_line": line,
                    }),
                    hint: "Review a named mode. Preserve defaults, validation and public callers."
                        .to_owned(),
                    fix: None,
                }),
            );
        }
    }
    found
}
