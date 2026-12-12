//! idioms/conditional-dict-unpacking and typing/implicit-keyword-contract review two distinct ways to hide fields behind **.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{BindingCounts, unshadowed_bindings};
use crate::checker::analysis::dictionaries::{assignment, string_keys};
use crate::checker::analysis::nodes::{parse_eval, walk_statements};
use crate::checker::analysis::walk::{TreeNode, nodes_below, tree_nodes};
use crate::checker::files::is_identifier;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashMap;

pub fn conditional(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for node in tree_nodes(input.parsed.module()) {
        let TreeNode::Expression(Expr::Dict(dict)) = node else {
            continue;
        };
        let mut branches = dict
            .items
            .iter()
            .filter(|item| item.key.is_none() && matches!(item.value, Expr::If(_)));
        let Some(first) = branches.next() else {
            continue;
        };
        let count = 1 + branches.count();
        let (line, column) = input.place(first.value.start());
        found.push(input.violation(Finding {
            message: "Dictionary construction hides optional fields behind conditional ** unpacking".to_owned(),
            line, column, end_line: None, end_column: None,
            expected: json!({"count": count}),
            hint: "Build optional fields with explicit branches or a model serializer. Preserve evaluation order, key precedence and missing values.".to_owned(),
            fix: None,
        }));
    }
    found
}

pub fn implicit(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let bindings = unshadowed_bindings(&input.parsed.text.text, module, &["dict", "str"]);
    let mut found = Vec::new();
    for statement in walk_statements(module) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        let mut pairs = AdjacentCalls::default();
        pairs.visit_body(&function.body);
        if pairs.found.is_empty() {
            continue;
        }
        // Include nested references, so a closure that also uses the options
        // prevents a suggestion to remove the dictionary.
        let counts = BindingCounts::of_statements(&function.body);
        let mut reads = HashMap::new();
        for node in nodes_below(TreeNode::Statement(statement)) {
            if let TreeNode::Expression(Expr::Name(name)) = node
                && name.ctx.is_load()
            {
                *reads.entry(name.id.as_str()).or_insert(0usize) += 1;
            }
        }
        for (binding, call) in pairs.found {
            let Some((name, dict)) = assignment(binding, &bindings) else {
                continue;
            };
            if counts.get(name) != 1 || reads.get(name) != Some(&1) {
                continue;
            }
            let mut unpacked = call.arguments.keywords.iter().filter(|kw| kw.arg.is_none());
            let Some(keyword) = unpacked.next() else {
                continue;
            };
            if unpacked.next().is_some()
                || !matches!(&keyword.value, Expr::Name(value) if value.id == name)
            {
                continue;
            }
            let Some(keys) = string_keys(dict) else {
                continue;
            };
            if keys.is_empty()
                || keys.len() != dict.items.len()
                || !keys.iter().all(|key| keyword_name(key))
                || call
                    .arguments
                    .keywords
                    .iter()
                    .filter_map(|kw| kw.arg.as_ref())
                    .any(|arg| keys.contains(arg.as_str()))
            {
                continue;
            }
            let (line, column) = input.place(keyword.start());
            found.push(input.violation(Finding {
                message: format!("**{name} hides fixed keyword arguments at its only call site"),
                line, column, end_line: None, end_column: None,
                expected: json!({"name": name, "keys": keys}),
                hint: "Pass the fields by keyword, keeping temporaries where needed to preserve evaluation order.".to_owned(),
                fix: None,
            }));
        }
    }
    found
}

// Parsing the identifier excludes reserved words and normalized spellings
// that would pass a different name from the original string.
fn keyword_name(key: &str) -> bool {
    is_identifier(key)
        && parse_eval(key)
            .is_some_and(|parsed| matches!(parsed.expr(), Expr::Name(name) if name.id == key))
}

#[derive(Default)]
struct AdjacentCalls<'a> {
    found: Vec<(&'a Stmt, &'a ExprCall)>,
}

impl<'a> Visitor<'a> for AdjacentCalls<'a> {
    fn visit_body(&mut self, body: &'a [Stmt]) {
        for pair in body.windows(2) {
            if !matches!(pair[0], Stmt::Assign(_) | Stmt::AnnAssign(_)) {
                continue;
            }
            let value = match &pair[1] {
                Stmt::Expr(node) => Some(node.value.as_ref()),
                Stmt::Return(node) => node.value.as_deref(),
                Stmt::Assign(node) => Some(node.value.as_ref()),
                Stmt::AnnAssign(node) => node.value.as_deref(),
                _ => None,
            };
            let Some(mut value) = value else { continue };
            if let Expr::Await(node) = value {
                value = &node.value;
            }
            if let Expr::Call(call) = value
                && call.arguments.keywords.iter().any(|kw| kw.arg.is_none())
            {
                self.found.push((&pair[0], call));
            }
        }
        visitor::walk_body(self, body);
    }

    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        if !matches!(stmt, Stmt::FunctionDef(_) | Stmt::ClassDef(_)) {
            visitor::walk_stmt(self, stmt);
        }
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}
