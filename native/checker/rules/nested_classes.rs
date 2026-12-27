//! layout/forbidden-nested-class: independent types inside functions and classes.
use super::{FileKind, Finding, RuleInput};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::captures::{Capture, captures};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::cell::OnceCell;

pub fn check(input: &RuleInput<'_>, kind: FileKind) -> Vec<Violation> {
    let mut classes = Classes {
        input,
        kind,
        parents: Vec::new(),
        found: Vec::new(),
    };
    classes.visit_body(&input.parsed.module().body);
    classes.found
}

struct Classes<'a, 'b> {
    input: &'b RuleInput<'a>,
    kind: FileKind,
    parents: Vec<Parent<'a>>,
    found: Vec<Violation>,
}

/// Most scopes contain no class. Collect their bindings only on first use.
struct Parent<'a> {
    definition: &'a Stmt,
    bindings: OnceCell<BindingCounts<'a>>,
}

impl<'a> Parent<'a> {
    fn bindings(&self) -> &BindingCounts<'a> {
        self.bindings.get_or_init(|| match self.definition {
            Stmt::ClassDef(node) => BindingCounts::class_namespace(node),
            Stmt::FunctionDef(node) => BindingCounts::of_function(node),
            _ => unreachable!(),
        })
    }
}

impl<'a> Visitor<'a> for Classes<'a, '_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        let body = match stmt {
            Stmt::ClassDef(class) => {
                self.review(stmt, class);
                &class.body
            }
            Stmt::FunctionDef(function) => &function.body,
            _ => return visitor::walk_stmt(self, stmt),
        };
        self.parents.push(Parent {
            definition: stmt,
            bindings: OnceCell::new(),
        });
        self.visit_body(body);
        self.parents.pop();
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}

impl<'a> Classes<'a, '_> {
    fn review(&mut self, stmt: &'a Stmt, class: &StmtClassDef) {
        let Some(parent) = self.parents.last() else {
            return;
        };
        if self.kind == FileKind::Test && matches!(parent.definition, Stmt::FunctionDef(_)) {
            return;
        }
        if self
            .parents
            .iter()
            .rev()
            .any(|scope| captures(stmt, scope.bindings()) != Capture::Independent)
        {
            return;
        }
        let (scope, owner) = match parent.definition {
            Stmt::ClassDef(node) => ("class", node.name.as_str()),
            Stmt::FunctionDef(node) => ("function", node.name.as_str()),
            _ => unreachable!(),
        };
        let name = class.name.as_str();
        let (line, column) = self.input.place(class.name.start());
        let (end_line, end_column) = self.input.place(class.name.end());
        self.found.push(self.input.violation(Finding {
            message: format!("Class {name} is nested in {scope} {owner} without using enclosing state"),
            line, column, end_line: Some(end_line), end_column: Some(end_column),
            expected: json!({
                "class": name,
                "owner": owner,
                "scope": scope,
                "automatic_extraction": false,
            }),
            hint: format!("Move {name} to module scope and update references. Check public paths, class identity and framework registration first."),
            fix: None,
        }));
    }
}
