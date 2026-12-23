//! Which calls a method returns as `Self`.
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::parse_eval;
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Operator, Stmt, StmtFunctionDef};
use ruff_text_size::{Ranged, TextRange};
use std::collections::{HashMap, HashSet};

/// The calls whose result a function returns or yields as `Self`.
///
/// In `Self` and `Self | None` every returned call counts. In another type, such as
/// `tuple[Self, Item]`, only a call on the receiver of the method is known to be `Self`.
pub fn returned_as_self(parsed: &ParsedSource) -> HashSet<TextRange> {
    let mut functions = Functions {
        names: unshadowed_bindings(&parsed.text.text, parsed.module(), &[]),
        calls: HashSet::new(),
    };
    functions.visit_body(&parsed.module().body);
    functions.calls
}

struct Functions {
    names: HashMap<String, String>,
    calls: HashSet<TextRange>,
}

impl<'a> Visitor<'a> for Functions {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Stmt::FunctionDef(function) = statement
            && let Some(annotation) = function.returns.as_deref()
            && let Some(place) = self.place_of_self(annotation)
        {
            let receiver = first_parameter(function);
            let own = |call: &ExprCall| receiver.is_some() && root_name(call) == receiver;
            self.calls.extend(
                returned_calls(function)
                    .into_iter()
                    .filter(|call| place == Place::Whole || own(call))
                    .map(Ranged::range),
            );
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}

/// Where an annotation names `Self`.
#[derive(Clone, Copy, PartialEq)]
enum Place {
    /// `Self` or `Self | None`.
    Whole,
    /// Inside another type.
    Part,
}

impl Functions {
    fn place_of_self(&self, annotation: &Expr) -> Option<Place> {
        match annotation {
            Expr::StringLiteral(text) => {
                self.place_of_self(parse_eval(text.value.to_str())?.expr())
            }
            Expr::BinOp(union) if union.op == Operator::BitOr => {
                match (union.left.as_ref(), union.right.as_ref()) {
                    (Expr::NoneLiteral(_), other) | (other, Expr::NoneLiteral(_)) => {
                        self.place_of_self(other)
                    }
                    (left, right) => self.part([left, right]),
                }
            }
            Expr::Subscript(item) if self.is_typing(&item.value, "Optional") => {
                self.place_of_self(&item.slice)
            }
            Expr::Subscript(item) => self.part([item.slice.as_ref()]),
            Expr::Tuple(items) => self.part(&items.elts),
            name => self.is_typing(name, "Self").then_some(Place::Whole),
        }
    }

    fn part<'a>(&self, items: impl IntoIterator<Item = &'a Expr>) -> Option<Place> {
        items
            .into_iter()
            .any(|item| self.place_of_self(item).is_some())
            .then_some(Place::Part)
    }

    fn is_typing(&self, expression: &Expr, name: &str) -> bool {
        qualified_name(expression, &self.names).is_some_and(|qualified| {
            qualified.rsplit_once('.').is_some_and(|(module, item)| {
                matches!(module, "typing" | "typing_extensions") && item == name
            })
        })
    }
}

fn first_parameter(function: &StmtFunctionDef) -> Option<&str> {
    let parameters = &function.parameters;
    let first = parameters.posonlyargs.first().or(parameters.args.first())?;
    Some(first.parameter.name.as_str())
}

/// The name a chain of calls starts from: `self` in `self.first().second()`, and
/// `cls` in `cls().first()`.
fn root_name(call: &ExprCall) -> Option<&str> {
    let mut called = call.func.as_ref();
    loop {
        let object = match called {
            Expr::Attribute(method) => method.value.as_ref(),
            other => other,
        };
        match object {
            Expr::Call(inner) => called = inner.func.as_ref(),
            Expr::Name(name) => return Some(name.id.as_str()),
            _ => return None,
        }
    }
}

/// The calls whose result `function` returns, directly or through a local name.
fn returned_calls(function: &StmtFunctionDef) -> Vec<&ExprCall> {
    let mut body = Body::default();
    body.visit_body(&function.body);
    let mut results = Results::default();
    for value in body.returned {
        results.visit_expr(value);
    }
    let mut followed = HashSet::new();
    while let Some(name) = results.names.pop() {
        if !followed.insert(name) {
            continue;
        }
        for (_, value) in body.assigned.iter().filter(|(local, _)| *local == name) {
            results.visit_expr(value);
        }
    }
    results.calls
}

/// What a function returns, yields and assigns, without its nested definitions.
#[derive(Default)]
struct Body<'a> {
    returned: Vec<&'a Expr>,
    assigned: Vec<(&'a str, &'a Expr)>,
}

impl<'a> Body<'a> {
    fn assign(&mut self, target: &'a Expr, value: &'a Expr) {
        if let Expr::Name(name) = target {
            self.assigned.push((name.id.as_str(), value));
        }
    }
}

impl<'a> Visitor<'a> for Body<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
            Stmt::Return(node) => self.returned.extend(node.value.as_deref()),
            Stmt::Assign(node) => {
                for target in &node.targets {
                    self.assign(target, &node.value);
                }
            }
            Stmt::AnnAssign(node) => {
                if let Some(value) = &node.value {
                    self.assign(&node.target, value);
                }
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Lambda(_) => return,
            Expr::Yield(node) => self.returned.extend(node.value.as_deref()),
            Expr::YieldFrom(node) => self.returned.push(&node.value),
            Expr::Named(node) => self.assign(&node.target, &node.value),
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }
}

/// The calls and names that can be the value of an expression or a part of it.
///
/// Arguments are not: another function decides what becomes of them.
#[derive(Default)]
struct Results<'a> {
    calls: Vec<&'a ExprCall>,
    names: Vec<&'a str>,
}

impl<'a> Visitor<'a> for Results<'a> {
    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Call(call) => {
                self.calls.push(call);
                if let Expr::Attribute(method) = call.func.as_ref() {
                    self.visit_expr(&method.value);
                }
            }
            Expr::Name(name) => self.names.push(name.id.as_str()),
            Expr::If(choice) => {
                self.visit_expr(&choice.body);
                self.visit_expr(&choice.orelse);
            }
            Expr::Lambda(_) => {}
            _ => visitor::walk_expr(self, expression),
        }
    }
}
