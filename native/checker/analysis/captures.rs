//! Conservative dependencies of a nested definition on one enclosing namespace.
use super::bindings::BindingCounts;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprContext, Stmt};

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Capture {
    Independent,
    Receiver,
    Other,
}

/// Include the header, class body and deferred reads in methods and closures.
/// A callable's arguments shadow outer names only inside the callable's body.
pub fn captures<'a>(definition: &'a Stmt, outer: &BindingCounts<'a>) -> Capture {
    let mut reads = Reads {
        outer,
        locals: Vec::new(),
        capture: Capture::Independent,
    };
    reads.visit_stmt(definition);
    reads.capture
}

struct Reads<'a, 'b> {
    outer: &'b BindingCounts<'a>,
    locals: Vec<BindingCounts<'a>>,
    capture: Capture,
}

impl<'a> Visitor<'a> for Reads<'a, '_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::Nonlocal(_) | Stmt::Global(_) => self.capture = Capture::Other,
            Stmt::FunctionDef(function) => {
                for decorator in &function.decorator_list {
                    self.visit_decorator(decorator);
                }
                if let Some(params) = &function.type_params {
                    self.visit_type_params(params);
                }
                self.visit_parameters(&function.parameters);
                if let Some(result) = &function.returns {
                    self.visit_annotation(result);
                }
                self.locals.push(BindingCounts::of_function(function));
                self.visit_body(&function.body);
                self.locals.pop();
            }
            _ => visitor::walk_stmt(self, stmt),
        }
    }

    fn visit_annotation(&mut self, expr: &'a Expr) {
        if matches!(expr, Expr::StringLiteral(_)) {
            self.capture = Capture::Other;
        }
        visitor::walk_annotation(self, expr);
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        if self.capture == Capture::Other {
            return;
        }
        if let Expr::Name(node) = expr
            && node.ctx == ExprContext::Load
        {
            let name = node.id.as_str();
            if matches!(name, "super" | "__class__" | "locals" | "eval" | "exec") {
                self.capture = Capture::Other;
            } else if self.outer.get(name) != 0
                && !self.locals.iter().any(|scope| scope.get(name) != 0)
            {
                // A reference to self in the helper's signature cannot move to the class.
                self.capture = if name == "self" && !self.locals.is_empty() {
                    Capture::Receiver
                } else {
                    Capture::Other
                };
            }
        }
        visitor::walk_expr(self, expr);
    }
}
