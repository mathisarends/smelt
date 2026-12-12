//! typing/implicit-keyword-contract: open keyword parameters on functions that own their interface.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{annotation_name, qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::{is_constant, walk_statements};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Keyword, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let bindings = unshadowed_bindings(
        &input.parsed.text.text,
        module,
        &["object", "classmethod", "staticmethod"],
    );
    let mut found = Vec::new();
    for statement in walk_statements(module) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        let Some(parameter) = &function.parameters.kwarg else {
            continue;
        };
        let name = function.name.as_str();
        if (name.starts_with("__") && name.ends_with("__"))
            || function.decorator_list.iter().any(|decorator| {
                !matches!(
                    qualified_name(&decorator.expression, &bindings).as_deref(),
                    Some("builtins.classmethod" | "builtins.staticmethod")
                )
            })
            || function.body.iter().all(|stmt| match stmt {
                Stmt::Pass(_) | Stmt::Raise(_) => true,
                Stmt::Expr(node) => is_constant(&node.value),
                _ => false,
            })
        {
            continue;
        }
        let kind = match parameter.annotation.as_deref() {
            None => "unannotated",
            Some(annotation) => match annotation_name(annotation, &bindings).as_deref() {
                Some("typing.Any" | "typing_extensions.Any") => "Any",
                Some("builtins.object") => "object",
                _ => continue,
            },
        };
        let param = parameter.name.as_str();
        let mut usage = Usage {
            name: param,
            forwarded: false,
            other: false,
        };
        usage.visit_body(&function.body);
        if usage.forwarded && !usage.other {
            continue;
        }
        let (line, column) = input.place(parameter.name.start());
        found.push(input.violation(Finding {
            message: format!("{name} accepts arbitrary keys and values through **{param}"),
            line, column, end_line: None, end_column: None,
            expected: json!({"function": name, "parameter": param, "kind": kind}),
            hint: "Declare keyword-only parameters or accept a named options model. Use Unpack[Options] for a fixed keyword interface.".to_owned(),
            fix: None,
        }));
    }
    found
}

struct Usage<'a> {
    name: &'a str,
    forwarded: bool,
    other: bool,
}

impl<'a> Visitor<'a> for Usage<'_> {
    fn visit_keyword(&mut self, keyword: &'a Keyword) {
        if keyword.arg.is_none()
            && matches!(&keyword.value, Expr::Name(name) if name.id == self.name)
        {
            self.forwarded = true;
        } else {
            visitor::walk_keyword(self, keyword);
        }
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        if matches!(expr, Expr::Name(name) if name.id == self.name) {
            self.other = true;
        }
        visitor::walk_expr(self, expr);
    }

    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        if !matches!(stmt, Stmt::FunctionDef(_) | Stmt::ClassDef(_)) {
            visitor::walk_stmt(self, stmt);
        }
    }
}
