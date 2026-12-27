//! Placement of helpers declared directly inside production functions and methods.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::captures::{Capture, captures};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for statement in &input.parsed.module().body {
        match statement {
            Stmt::FunctionDef(function) => review(input, function, false, &mut found),
            Stmt::ClassDef(class) if class.type_params.is_none() => {
                for member in &class.body {
                    if let Stmt::FunctionDef(method) = member {
                        review(input, method, true, &mut found);
                    }
                }
            }
            _ => {}
        }
    }
    found
}

fn review(
    input: &RuleInput<'_>,
    owner: &StmtFunctionDef,
    method: bool,
    found: &mut Vec<Violation>,
) {
    let mut bindings = None;
    let mut writes = None;
    for statement in &owner.body {
        let Stmt::FunctionDef(helper) = statement else {
            continue;
        };
        if !helper.decorator_list.is_empty() {
            continue;
        }
        let outer = bindings.get_or_insert_with(|| BindingCounts::of_function(owner));
        let name = helper.name.as_str();
        let all = writes.get_or_insert_with(|| BindingCounts::direct_of_statements(&owner.body));
        if outer.get(name) != 1 || all.get(name) != 1 || !used_as_helper(owner, name) {
            continue;
        }
        let capture = captures(statement, outer);
        if capture == Capture::Other
            || (capture == Capture::Receiver && !(method && instance_method(owner, outer)))
        {
            continue;
        }
        let (destination, reason, hint) = if capture == Capture::Receiver {
            (
                "method",
                "uses only self from its enclosing method",
                "Move the helper to a private method and update calls and callbacks to use self. Check for inherited names and preserve binding.",
            )
        } else {
            (
                "module",
                "uses no enclosing function state",
                "Move the helper to a private module function and update calls and callbacks. Check the name, defaults and annotations before moving it.",
            )
        };
        let (line, column) = input.place(helper.name.start());
        let (end_line, end_column) = input.place(helper.name.end());
        found.push(input.violation(Finding {
            message: format!("Local helper {name} in {} {reason}", owner.name),
            line,
            column,
            end_line: Some(end_line),
            end_column: Some(end_column),
            expected: json!({
                "owner": owner.name.as_str(),
                "helper": name,
                "destination": destination,
                "automatic_extraction": false,
            }),
            hint: hint.to_owned(),
            fix: None,
        }));
    }
}

fn instance_method(owner: &StmtFunctionDef, outer: &BindingCounts<'_>) -> bool {
    let params = &owner.parameters;
    owner.decorator_list.is_empty()
        && outer.get("self") == 1
        && params
            .posonlyargs
            .iter()
            .chain(&params.args)
            .next()
            .is_some_and(|p| p.parameter.name.as_str() == "self")
}

/// Require every read to be a call or a direct argument. A returned callable,
/// an assignment or a read through an attribute can depend on its identity.
fn used_as_helper(owner: &StmtFunctionDef, name: &str) -> bool {
    let mut uses = Uses {
        name,
        reads: 0,
        calls: 0,
    };
    uses.visit_body(&owner.body);
    uses.reads > 0 && uses.reads == uses.calls
}

struct Uses<'a> {
    name: &'a str,
    reads: usize,
    calls: usize,
}

impl<'a> Visitor<'a> for Uses<'_> {
    fn visit_expr(&mut self, expr: &'a Expr) {
        match expr {
            Expr::Name(node) if node.id.as_str() == self.name => self.reads += 1,
            Expr::Call(call) => {
                self.calls += std::iter::once(call.func.as_ref())
                    .chain(&call.arguments.args)
                    .chain(call.arguments.keywords.iter().map(|kw| &kw.value))
                    .filter(|value| matches!(value, Expr::Name(n) if n.id.as_str() == self.name))
                    .count();
            }
            _ => {}
        }
        visitor::walk_expr(self, expr);
    }
}
