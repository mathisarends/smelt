//! Dependencies and uses of nested definitions in an enclosing namespace.
use super::bindings::{BindingCounts, FileBindings, qualified_name};
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprContext, Stmt, StmtFunctionDef};

/// Count direct calls and callback arguments separately from other references.
pub struct CallUses<'a> {
    name: &'a str,
    pub references: usize,
    pub calls: usize,
    pub arguments: usize,
}

impl<'a> CallUses<'a> {
    pub fn of(owner: &StmtFunctionDef, name: &'a str) -> Self {
        let mut uses = Self {
            name,
            references: 0,
            calls: 0,
            arguments: 0,
        };
        uses.visit_body(&owner.body);
        uses
    }

    fn matches(&self, expr: &Expr) -> bool {
        matches!(expr, Expr::Name(node) if node.id.as_str() == self.name)
    }
}

impl<'a> Visitor<'a> for CallUses<'_> {
    fn visit_expr(&mut self, expr: &'a Expr) {
        if self.matches(expr) {
            self.references += 1;
        } else if let Expr::Call(call) = expr {
            self.calls += usize::from(self.matches(&call.func));
            self.arguments += call
                .arguments
                .args
                .iter()
                .chain(call.arguments.keywords.iter().map(|kw| &kw.value))
                .filter(|value| self.matches(value))
                .count();
        }
        visitor::walk_expr(self, expr);
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Capture {
    Independent,
    Receiver,
    Other,
}

/// Include the header, class body and deferred reads in methods and closures.
/// A callable's arguments shadow outer names only inside the callable's body.
pub fn captures<'a>(
    definition: &'a Stmt,
    outer: &BindingCounts<'a>,
    file: &FileBindings<'_>,
) -> Capture {
    let mut reads = Reads {
        outer,
        file,
        locals: Vec::new(),
        class_cell: ClassCell::Enclosing,
        capture: Capture::Independent,
    };
    reads.visit_stmt(definition);
    reads.capture
}

/// The class that `super()` and `__class__` refer to at the current position.
#[derive(Clone, Copy, PartialEq, Eq)]
enum ClassCell {
    /// A class around the reviewed definition, which stays behind in a move.
    Enclosing,
    /// The body of a class in the reviewed definition. Its methods get that
    /// class, the body itself still reads the enclosing one.
    Body,
    /// A class in the reviewed definition, which moves along.
    Own,
}

struct Reads<'a, 'b, 'f> {
    outer: &'b BindingCounts<'a>,
    file: &'b FileBindings<'f>,
    locals: Vec<BindingCounts<'a>>,
    class_cell: ClassCell,
    capture: Capture,
}

impl<'a> Visitor<'a> for Reads<'a, '_, '_> {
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
                let around = self.class_cell;
                if around == ClassCell::Body {
                    self.class_cell = ClassCell::Own;
                }
                self.locals.push(BindingCounts::of_function(function));
                self.visit_body(&function.body);
                self.locals.pop();
                self.class_cell = around;
            }
            Stmt::ClassDef(class) => {
                for decorator in &class.decorator_list {
                    self.visit_decorator(decorator);
                }
                if let Some(params) = &class.type_params {
                    self.visit_type_params(params);
                }
                if let Some(arguments) = &class.arguments {
                    self.visit_arguments(arguments);
                }
                let around = self.class_cell;
                if around == ClassCell::Enclosing {
                    self.class_cell = ClassCell::Body;
                }
                self.visit_body(&class.body);
                self.class_cell = around;
            }
            _ => visitor::walk_stmt(self, stmt),
        }
    }

    fn visit_annotation(&mut self, expr: &'a Expr) {
        if quotes_reference(expr, self.file) {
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
            let enclosing_class =
                matches!(name, "super" | "__class__") && self.class_cell != ClassCell::Own;
            if enclosing_class || matches!(name, "locals" | "eval" | "exec") {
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

/// A string in a type position can name a definition of the enclosing scope.
/// The strings of `Literal` are values. `Annotated` metadata is data for the
/// library that reads it; neither Python nor a type checker resolves it.
fn quotes_reference(annotation: &Expr, file: &FileBindings<'_>) -> bool {
    let quotes = |part: &Expr| quotes_reference(part, file);
    match annotation {
        Expr::StringLiteral(_) => true,
        Expr::Subscript(node) => {
            let form = qualified_name(&node.value, file.imports());
            match (form.as_deref(), node.slice.as_ref()) {
                (Some("typing.Literal" | "typing_extensions.Literal"), _) => false,
                (Some("typing.Annotated" | "typing_extensions.Annotated"), Expr::Tuple(index)) => {
                    index.elts.first().is_some_and(quotes)
                }
                (_, slice) => quotes(slice),
            }
        }
        Expr::Tuple(node) => node.elts.iter().any(quotes),
        Expr::List(node) => node.elts.iter().any(quotes),
        Expr::BinOp(node) => quotes(&node.left) || quotes(&node.right),
        Expr::Starred(node) => quotes(&node.value),
        _ => false,
    }
}
