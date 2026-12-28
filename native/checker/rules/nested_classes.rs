//! layout/forbidden-nested-class: independent types inside functions and classes.
use super::{FileKind, Finding, RuleInput};
use crate::checker::analysis::bindings::{BindingCounts, qualified_name};
use crate::checker::analysis::captures::{CallUses, Capture, captures};
use crate::checker::analysis::nodes::{is_literal, walk_statements};
use crate::checker::violation::Violation;
use ruff_python_ast::comparable::ComparableStmt;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef, StmtWith};
use ruff_text_size::Ranged;
use serde_json::json;
use std::cell::OnceCell;

pub fn check(input: &RuleInput<'_>, kind: FileKind) -> Vec<Violation> {
    let mut classes = Classes {
        input,
        kind,
        parents: Vec::new(),
        definitions: OnceCell::new(),
        found: Vec::new(),
    };
    classes.visit_body(&input.parsed.module().body);
    classes.found
}

struct Classes<'a, 'b> {
    input: &'b RuleInput<'a>,
    kind: FileKind,
    parents: Vec<Parent<'a>>,
    /// Every class statement of the file, collected once a declaration needs them.
    definitions: OnceCell<Vec<&'a Stmt>>,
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
            Stmt::With(block) if self.expects_error(block) => return,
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
    /// Defining the class can itself be the operation expected to fail.
    fn expects_error(&self, block: &StmtWith) -> bool {
        self.kind == FileKind::Test
            && block.items.iter().any(|item| {
                let Expr::Call(call) = &item.context_expr else {
                    return false;
                };
                qualified_name(&call.func, self.input.bindings.imports()).as_deref()
                    == Some("pytest.raises")
            })
    }

    fn review(&mut self, stmt: &'a Stmt, class: &StmtClassDef) {
        let Some(parent) = self.parents.last() else {
            return;
        };
        if self.kind == FileKind::Test
            && let Stmt::FunctionDef(test) = parent.definition
            && test.name.starts_with("test_")
            && (single_use_double(parent, test, class) || self.single_declaration(stmt, class))
        {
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

    /// A name or one attribute shows what its test is about. Copies belong together.
    fn single_declaration(&self, stmt: &'a Stmt, class: &StmtClassDef) -> bool {
        let [statement] = class.body.as_slice() else {
            return false;
        };
        let declares = match statement {
            Stmt::Pass(_) => true,
            Stmt::Expr(node) => node.value.is_ellipsis_literal_expr(),
            Stmt::Assign(node) => matches!(node.targets.as_slice(), [Expr::Name(_)]),
            Stmt::AnnAssign(node) => node.target.is_name_expr(),
            _ => false,
        };
        declares && self.only_dataclass_decorators(class) && !self.has_copy(stmt)
    }

    /// The standard dataclass decorator registers the class nowhere.
    fn only_dataclass_decorators(&self, class: &StmtClassDef) -> bool {
        class.decorator_list.iter().all(|decorator| {
            let target = match &decorator.expression {
                Expr::Call(call) => call.func.as_ref(),
                other => other,
            };
            qualified_name(target, self.input.bindings.imports()).as_deref()
                == Some("dataclasses.dataclass")
        })
    }

    /// Another class statement with the same name, decorators, bases and body.
    fn has_copy(&self, stmt: &'a Stmt) -> bool {
        let definition = ComparableStmt::from(stmt);
        self.definitions
            .get_or_init(|| {
                let mut statements = walk_statements(self.input.parsed.module());
                statements.retain(|statement| statement.is_class_def_stmt());
                statements
            })
            .iter()
            .any(|other| !std::ptr::eq(*other, stmt) && ComparableStmt::from(*other) == definition)
    }
}

fn single_use_double(parent: &Parent<'_>, test: &StmtFunctionDef, class: &StmtClassDef) -> bool {
    let name = class.name.as_str();
    minimal_double(class) && parent.bindings().get(name) == 1 && constructed_once(test, name)
}

fn minimal_double(class: &StmtClassDef) -> bool {
    let [Stmt::FunctionDef(method)] = class.body.as_slice() else {
        return false;
    };
    if class.bases().is_empty()
        || !class.decorator_list.is_empty()
        || !method.decorator_list.is_empty()
    {
        return false;
    }
    match method.body.as_slice() {
        [Stmt::Raise(_)] => true,
        [Stmt::Return(result)] => result.value.as_deref().is_some_and(is_literal),
        _ => false,
    }
}

/// One call site and no other references, including passing the type as a value.
fn constructed_once(test: &StmtFunctionDef, name: &str) -> bool {
    let uses = CallUses::of(test, name);
    uses.references == 1 && uses.calls == 1
}
