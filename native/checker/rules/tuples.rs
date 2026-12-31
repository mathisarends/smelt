//! modeling/anonymous-tuple-record: `modeling/anonymous-tuple-record`.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::dotted_name;
use crate::checker::analysis::unparse::unparse;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::BTreeSet;

pub const DEFAULT_MIN_ITEMS: usize = 3;
const TUPLES: [&str; 4] = ["tuple", "Tuple", "typing.Tuple", "typing_extensions.Tuple"];
const EXEMPT_DECORATORS: [&str; 2] = ["override", "overload"];

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let minimum = input.contracts.threshold(
        &input.source.module,
        "anonymous_tuple_min_items",
        DEFAULT_MIN_ITEMS,
    );
    let module = input.parsed.module();
    let source = input.parsed.text.text.as_str();
    let mut annotations = Annotations {
        found: Vec::new(),
        public_scope: true,
    };
    annotations.visit_body(&module.body);
    let mut found = Vec::new();
    for (annotation, parameter) in annotations.found {
        let mut tuples = TupleTypes { found: Vec::new() };
        tuples.visit_expr(annotation);
        for (node, elements) in tuples.found {
            if elements.len() < minimum {
                continue;
            }
            let spelled: Vec<String> = elements
                .iter()
                .map(|element| unparse(source, element))
                .collect();
            let repeated: BTreeSet<&String> = spelled
                .iter()
                .filter(|element| spelled.iter().filter(|other| other == element).count() > 1)
                .collect();
            let tuple = unparse(source, node);
            let reason = if repeated.is_empty() {
                format!("{minimum} or more elements")
            } else {
                "repeated element type".to_owned()
            };
            let (message, mut expected) = match parameter {
                Some(name) => (
                    format!("{tuple} in parameter {name} leaves its fields unnamed ({reason})"),
                    json!({"tuple": tuple, "parameter": name}),
                ),
                None => (
                    format!("{tuple} leaves its fields unnamed ({reason})"),
                    json!({"tuple": tuple}),
                ),
            };
            expected["min_items"] = json!(minimum);
            expected["elements"] = json!(spelled);
            expected["repeated"] = json!(repeated);
            expected["automatic_rewrite"] = json!(false);
            let (line, column) = input.place(node.start());
            found.push(input.violation(Finding {
                message,
                line,
                column,
                end_line: None,
                end_column: None,
                expected,
                hint: "Name the fields with a NamedTuple or frozen dataclass.".to_owned(),
                fix: None,
            }));
        }
    }
    found
}

/// A dunder, override or overload signature, whose shape is decided elsewhere.
pub(super) fn dictated(function: &StmtFunctionDef) -> bool {
    let name = function.name.as_str();
    (name.starts_with("__") && name.ends_with("__")) || exempt_decorator(function)
}

/// A project's own `__init__`: its callers fill the parameters the author chose.
fn constructor(function: &StmtFunctionDef) -> bool {
    function.name.as_str() == "__init__" && !exempt_decorator(function)
}

fn exempt_decorator(function: &StmtFunctionDef) -> bool {
    function.decorator_list.iter().any(|decorator| {
        dotted_name(&decorator.expression).is_some_and(|dotted| {
            EXEMPT_DECORATORS.contains(&dotted.rsplit('.').next().unwrap_or(&dotted))
        })
    })
}

/// Annotations with the parameter each one declares, if any.
struct Annotations<'a> {
    found: Vec<(&'a Expr, Option<&'a str>)>,
    public_scope: bool,
}

impl<'a> Visitor<'a> for Annotations<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let public_scope = self.public_scope;
        match statement {
            Stmt::ClassDef(node) => self.public_scope &= !node.name.starts_with('_'),
            Stmt::FunctionDef(node) => {
                let public =
                    self.public_scope && (!node.name.starts_with('_') || constructor(node));
                self.public_scope = false;
                if !dictated(node) || constructor(node) {
                    if !public {
                        let parameters = &node.parameters;
                        let listed = parameters
                            .iter_non_variadic_params()
                            .map(|item| &item.parameter);
                        let variadic = parameters.vararg.iter().chain(&parameters.kwarg);
                        self.found
                            .extend(listed.chain(variadic.map(Box::as_ref)).filter_map(
                                |parameter| {
                                    Some((
                                        parameter.annotation.as_deref()?,
                                        Some(parameter.name.as_str()),
                                    ))
                                },
                            ));
                    }
                    self.found
                        .extend(node.returns.as_deref().map(|returns| (returns, None)));
                }
            }
            Stmt::AnnAssign(node) => {
                self.found.push((&node.annotation, None));
                let alias = dotted_name(&node.annotation)
                    .is_some_and(|name| name == "TypeAlias" || name == "typing.TypeAlias");
                if alias {
                    self.found
                        .extend(node.value.as_deref().map(|value| (value, None)));
                }
            }
            Stmt::TypeAlias(node) => self.found.push((&node.value, None)),
            _ => {}
        }
        visitor::walk_stmt(self, statement);
        self.public_scope = public_scope;
    }
}

/// Fixed-length tuple subscripts with their element nodes.
struct TupleTypes<'a> {
    found: Vec<(&'a Expr, &'a [Expr])>,
}

impl<'a> Visitor<'a> for TupleTypes<'a> {
    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Subscript(node) = expression
            && let Expr::Tuple(slice) = node.slice.as_ref()
            && dotted_name(&node.value).is_some_and(|name| TUPLES.contains(&name.as_str()))
            && !slice.elts.iter().any(Expr::is_ellipsis_literal_expr)
        {
            self.found.push((expression, &slice.elts));
        }
        visitor::walk_expr(self, expression);
    }
}
