//! A dictionary display embedded in a larger expression and read immediately.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::dotted_name;
use crate::checker::analysis::nodes::is_literal;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprContext, ExprDict, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;

const MIN_ENTRIES: usize = 3;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut lookups = Lookups {
        input,
        found: Vec::new(),
    };
    lookups.visit_body(&input.parsed.module().body);
    lookups.found
}

struct Lookups<'a, 'b> {
    input: &'a RuleInput<'b>,
    found: Vec<Violation>,
}

impl<'a> Visitor<'a> for Lookups<'_, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Stmt::Return(node) = statement
            && let Some(value) = &node.value
        {
            // A whole return can already be a named translation. Inspect its children.
            visitor::walk_expr(self, value);
        } else {
            visitor::walk_stmt(self, statement);
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Some((dict, form)) = lookup(expression) {
            let (line, column) = self.input.place(dict.start());
            let (end_line, end_column) = self.input.place(dict.end());
            self.found.push(self.input.violation(Finding {
                message: format!("An inline lookup hides a table of {} entries", dict.items.len()),
                line,
                column,
                end_line: Some(end_line),
                end_column: Some(end_column),
                expected: json!({"form": form, "entries": dict.items.len()}),
                hint: "Name the table or extract a function. Preserve missing-key behavior and eager evaluation of entries and defaults.".to_owned(),
                fix: None,
            }));
        }
        visitor::walk_expr(self, expression);
    }
}

fn lookup(expression: &Expr) -> Option<(&ExprDict, &'static str)> {
    let (receiver, form) = match expression {
        Expr::Subscript(node) if node.ctx == ExprContext::Load => (&*node.value, "subscript"),
        Expr::Call(call)
            if let Expr::Attribute(method) = &*call.func
                && method.attr.as_str() == "get"
                && call.arguments.keywords.is_empty()
                && matches!(call.arguments.args.len(), 1 | 2)
                && !call.arguments.args.iter().any(Expr::is_starred_expr) =>
        {
            (&*method.value, "get")
        }
        _ => return None,
    };
    let Expr::Dict(dict) = receiver else {
        return None;
    };
    (dict.items.len() >= MIN_ENTRIES
        && dict.items.iter().all(|item| {
            item.key
                .as_ref()
                .is_some_and(|key| is_literal(key) || dotted_name(key).is_some())
        }))
    .then_some((dict, form))
}
