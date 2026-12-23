//! Which calls a function returns as `Self` or a type variable.
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::parse_eval;
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Operator, Stmt, StmtFunctionDef, TypeParam};
use ruff_text_size::{Ranged, TextRange};
use std::collections::{HashMap, HashSet};

/// Calls for which a more general return type would break the signature.
pub fn generic_returns(parsed: &ParsedSource) -> HashSet<TextRange> {
    let mut functions = Functions {
        names: unshadowed_bindings(&parsed.text.text, parsed.module(), &[]),
        variables: HashSet::new(),
        calls: HashSet::new(),
    };
    for statement in &parsed.module().body {
        if let Stmt::Assign(node) = statement
            && let [Expr::Name(name)] = node.targets.as_slice()
            && let Expr::Call(call) = node.value.as_ref()
            && functions.is_typing(&call.func, "TypeVar")
        {
            functions.variables.insert(name.id.as_str());
        }
    }
    functions.visit_body(&parsed.module().body);
    functions.calls
}

struct Functions<'a> {
    names: HashMap<String, String>,
    variables: HashSet<&'a str>,
    calls: HashSet<TextRange>,
}

impl<'a> Visitor<'a> for Functions<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let parameters = match statement {
            Stmt::FunctionDef(node) => node.type_params.as_deref(),
            Stmt::ClassDef(node) => node.type_params.as_deref(),
            _ => None,
        };
        let mut local = Vec::new();
        if let Some(parameters) = parameters {
            for parameter in &parameters.type_params {
                if let TypeParam::TypeVar(item) = parameter
                    && self.variables.insert(item.name.as_str())
                {
                    local.push(item.name.as_str());
                }
            }
        }
        if let Stmt::FunctionDef(function) = statement
            && let Some(annotation) = function.returns.as_deref()
        {
            self.collect(function, annotation);
        }
        visitor::walk_stmt(self, statement);
        for name in local {
            self.variables.remove(name);
        }
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}

#[derive(Clone, Copy)]
enum Target<'a> {
    SelfType,
    Variable(&'a str),
}

/// Where an annotation names a type.
#[derive(Clone, Copy, PartialEq)]
enum Place {
    /// `Self` or `Self | None`.
    Whole,
    /// Inside another type.
    Part,
}

impl Functions<'_> {
    fn collect(&mut self, function: &StmtFunctionDef, annotation: &Expr) {
        let place = self.place(annotation, Target::SelfType);
        let mut parameters = HashSet::new();
        for variable in &self.variables {
            let target = Target::Variable(variable);
            if self.place(annotation, target).is_none() {
                continue;
            }
            for item in function.parameters.iter_non_variadic_params() {
                if let Some(parameter) = item.parameter.annotation()
                    && self.place(parameter, target) == Some(Place::Whole)
                {
                    parameters.insert(item.parameter.name.as_str());
                }
            }
        }
        if place.is_none() && parameters.is_empty() {
            return;
        }
        let receiver = first_parameter(function);
        for call in returned_calls(function) {
            let returned_self = place == Some(Place::Whole)
                || (place == Some(Place::Part)
                    && receiver.is_some()
                    && root_name(call) == receiver);
            let returned_parameter = call
                .func
                .as_attribute_expr()
                .and_then(|method| method.value.as_name_expr())
                .is_some_and(|model| parameters.contains(model.id.as_str()));
            if returned_self || returned_parameter {
                self.calls.insert(call.range());
            }
        }
    }

    fn place(&self, annotation: &Expr, target: Target<'_>) -> Option<Place> {
        match annotation {
            Expr::StringLiteral(text) => {
                self.place(parse_eval(text.value.to_str())?.expr(), target)
            }
            Expr::BinOp(union) if union.op == Operator::BitOr => {
                match (union.left.as_ref(), union.right.as_ref()) {
                    (Expr::NoneLiteral(_), other) | (other, Expr::NoneLiteral(_)) => {
                        self.place(other, target)
                    }
                    (left, right) => self.part([left, right], target),
                }
            }
            Expr::Subscript(item) if self.is_typing(&item.value, "Optional") => {
                self.place(&item.slice, target)
            }
            Expr::Subscript(item) if self.is_typing(&item.value, "Literal") => None,
            Expr::Subscript(item) if self.is_typing(&item.value, "Annotated") => {
                let first = item.slice.as_tuple_expr()?.elts.first()?;
                self.place(first, target)
            }
            Expr::Subscript(item) => self.part([item.slice.as_ref()], target),
            Expr::Tuple(items) => self.part(&items.elts, target),
            name => match target {
                Target::SelfType => self.is_typing(name, "Self"),
                Target::Variable(variable) => name
                    .as_name_expr()
                    .is_some_and(|node| node.id.as_str() == variable),
            }
            .then_some(Place::Whole),
        }
    }

    fn part<'a>(
        &self,
        items: impl IntoIterator<Item = &'a Expr>,
        target: Target<'_>,
    ) -> Option<Place> {
        items
            .into_iter()
            .any(|item| self.place(item, target).is_some())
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
