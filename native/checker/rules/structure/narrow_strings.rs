//! typing/prefer-narrow-string-parameter: a private method that branches on a `str`
//! parameter, and whose every call passes that parameter a string literal.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::dotted_name;
use crate::checker::analysis::nodes::all_classes;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    CmpOp, Expr, ExprAttribute, ExprCall, Parameter, Pattern, Stmt, StmtClassDef, StmtFunctionDef,
};
use ruff_text_size::{Ranged, TextRange};
use serde_json::json;
use std::collections::{HashMap, HashSet};

const MIN_VALUES: usize = 3;

/// A private method's name with the parameter that receives only literals.
pub(crate) struct Narrowed<'a> {
    pub class: &'a StmtClassDef,
    pub method: &'a StmtFunctionDef,
    pub parameter: &'a Parameter,
    /// The distinct literals in the order the calls pass them.
    pub values: Vec<String>,
    pub calls: Vec<&'a ExprCall>,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let narrowed = narrowed_parameters(context.sources);
    narrowed
        .into_iter()
        .enumerate()
        .flat_map(|(module, found)| {
            let (file, parsed) = context.sources[module];
            found
                .into_iter()
                .map(move |item| finding(file, parsed, &item))
        })
        .collect()
}

/// Per module, the parameters this rule reports.
pub(crate) fn narrowed_parameters<'a>(
    sources: &[(&'a SourceFile, &'a ParsedSource)],
) -> Vec<Vec<Narrowed<'a>>> {
    let facts: Vec<ModuleFacts<'a>> = sources
        .par_iter()
        .map(|(_, parsed)| ModuleFacts::of(parsed))
        .collect();
    let subclassed: HashSet<&str> = facts
        .iter()
        .flat_map(|fact| fact.bases.iter().copied())
        .collect();
    sources
        .par_iter()
        .enumerate()
        .map(|(module, (_, parsed))| {
            let elsewhere = |name: &str| {
                facts
                    .iter()
                    .enumerate()
                    .any(|(other, fact)| other != module && fact.private_attributes.contains(name))
            };
            let mut found = Vec::new();
            for class in all_classes(parsed.module()) {
                if subclassed.contains(class.name.as_str()) {
                    continue;
                }
                for method in methods(class) {
                    if elsewhere(method.name.as_str()) {
                        continue;
                    }
                    let Some(calls) = self_calls(&facts[module], class, method) else {
                        continue;
                    };
                    found.extend(narrowed(class, method, &calls));
                }
            }
            found
        })
        .collect()
}

/// The class's private instance methods with one definition, no decorator and a `str`
/// parameter.
fn methods(class: &StmtClassDef) -> Vec<&StmtFunctionDef> {
    let defined: Vec<&StmtFunctionDef> = class
        .body
        .iter()
        .filter_map(|statement| match statement {
            Stmt::FunctionDef(function) => Some(function),
            _ => None,
        })
        .collect();
    defined
        .iter()
        .copied()
        .filter(|function| {
            let name = function.name.as_str();
            let parameters = &function.parameters;
            name.starts_with('_')
                && !name.starts_with("__")
                && function.decorator_list.is_empty()
                && defined
                    .iter()
                    .filter(|other| other.name.as_str() == name)
                    .count()
                    == 1
                && parameters
                    .posonlyargs
                    .iter()
                    .chain(&parameters.args)
                    .chain(&parameters.kwonlyargs)
                    .any(|item| is_str(item.parameter.annotation.as_deref()))
        })
        .collect()
}

/// Every reference to the method as `self.<name>(...)` inside its class, or None when the
/// method escapes as a value, is called on another receiver or from outside the class.
fn self_calls<'a>(
    facts: &ModuleFacts<'a>,
    class: &StmtClassDef,
    method: &StmtFunctionDef,
) -> Option<Vec<&'a ExprCall>> {
    let name = method.name.as_str();
    let mut calls = Vec::new();
    for reference in facts
        .attributes
        .iter()
        .filter(|item| item.attr.as_str() == name)
    {
        let inside = class.range().contains_range(reference.range());
        let on_self =
            matches!(reference.value.as_ref(), Expr::Name(receiver) if receiver.id == "self");
        let call = facts.calls.get(&reference.range())?;
        if !inside || !on_self {
            return None;
        }
        calls.push(*call);
    }
    (!calls.is_empty()).then_some(calls)
}

fn narrowed<'a>(
    class: &'a StmtClassDef,
    method: &'a StmtFunctionDef,
    calls: &[&'a ExprCall],
) -> Vec<Narrowed<'a>> {
    if calls.iter().any(|call| unpacks(call)) {
        return Vec::new();
    }
    let parameters = &method.parameters;
    let positional: Vec<&Parameter> = parameters
        .posonlyargs
        .iter()
        .chain(&parameters.args)
        .map(|item| &item.parameter)
        .skip(1)
        .collect();
    let keyword_only = parameters.kwonlyargs.iter().map(|item| &item.parameter);
    let mut found = Vec::new();
    for parameter in positional.iter().copied().chain(keyword_only) {
        if !is_str(parameter.annotation.as_deref()) {
            continue;
        }
        let index = positional
            .iter()
            .position(|other| std::ptr::eq(*other, parameter));
        let by_keyword = !parameters
            .posonlyargs
            .iter()
            .any(|item| std::ptr::eq(&item.parameter, parameter));
        let mut values: Vec<String> = Vec::new();
        let all_literal = calls.iter().all(|call| {
            let passed = index
                .and_then(|index| call.arguments.args.get(index))
                .or_else(|| {
                    by_keyword
                        .then(|| {
                            call.arguments.keywords.iter().find(|keyword| {
                                keyword
                                    .arg
                                    .as_ref()
                                    .is_some_and(|arg| arg.as_str() == parameter.name.as_str())
                            })
                        })
                        .flatten()
                        .map(|keyword| &keyword.value)
                });
            let Some(Expr::StringLiteral(literal)) = passed else {
                return false;
            };
            let value = literal.value.to_str().to_owned();
            if !values.contains(&value) {
                values.push(value);
            }
            true
        });
        let name = parameter.name.as_str();
        if all_literal
            && values.len() >= MIN_VALUES
            && !rebinds(&method.body, name)
            && compares(&method.body, name)
        {
            found.push(Narrowed {
                class,
                method,
                parameter,
                values,
                calls: calls.to_vec(),
            });
        }
    }
    found
}

fn finding(file: &SourceFile, parsed: &ParsedSource, item: &Narrowed<'_>) -> StructureFinding {
    let qualified = format!("{}.{}", item.class.name, item.method.name);
    let parameter = item.parameter.name.as_str();
    let quoted: Vec<String> = item
        .values
        .iter()
        .map(|value| format!("{value:?}"))
        .collect();
    let lines: Vec<usize> = item
        .calls
        .iter()
        .map(|call| parsed.text.position(usize::from(call.start())).0)
        .collect();
    let (line, column) = parsed.text.position(usize::from(item.parameter.start()));
    StructureFinding {
        message: format!(
            "{parameter}: str of {qualified} only receives {} from its {} calls",
            enumerated(&quoted),
            item.calls.len()
        ),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: json!({
            "class": item.class.name.as_str(),
            "method": item.method.name.as_str(),
            "parameter": parameter,
            "values": item.values,
            "call_lines": lines,
            "automatic_rewrite": false,
        }),
        hint: format!(
            "If these are the supported values, annotate {parameter} with Literal[{}] or a StrEnum, and keep the serialized strings.",
            quoted.join(", ")
        ),
        ..StructureFinding::default()
    }
}

/// `"a", "b" and "c"`.
pub(super) fn enumerated(quoted: &[String]) -> String {
    match quoted.split_last() {
        Some((last, rest)) if !rest.is_empty() => format!("{} and {last}", rest.join(", ")),
        _ => quoted.join(""),
    }
}

/// `str`, spelled as the builtin.
fn is_str(annotation: Option<&Expr>) -> bool {
    annotation
        .and_then(dotted_name)
        .is_some_and(|name| name == "str" || name == "builtins.str")
}

fn unpacks(call: &ExprCall) -> bool {
    call.arguments.args.iter().any(Expr::is_starred_expr)
        || call
            .arguments
            .keywords
            .iter()
            .any(|keyword| keyword.arg.is_none())
}

/// Whether the body assigns `name` again, so later comparisons may see another value.
fn rebinds(body: &[Stmt], name: &str) -> bool {
    let mut targets = Rebinding { name, found: false };
    targets.visit_body(body);
    targets.found
}

/// Whether the body compares `name` with a string literal, a collection of them or a
/// `match` case.
fn compares(body: &[Stmt], name: &str) -> bool {
    let mut comparisons = Comparisons { name, found: false };
    comparisons.visit_body(body);
    comparisons.found
}

fn is_name(expression: &Expr, name: &str) -> bool {
    matches!(expression, Expr::Name(node) if node.id == name)
}

fn is_literal_or_collection(expression: &Expr) -> bool {
    match expression {
        Expr::StringLiteral(_) => true,
        Expr::Tuple(node) => node.elts.iter().all(Expr::is_string_literal_expr),
        Expr::List(node) => node.elts.iter().all(Expr::is_string_literal_expr),
        Expr::Set(node) => node.elts.iter().all(Expr::is_string_literal_expr),
        _ => false,
    }
}

fn literal_pattern(pattern: &Pattern) -> bool {
    match pattern {
        Pattern::MatchValue(node) => node.value.is_string_literal_expr(),
        Pattern::MatchOr(node) => node.patterns.iter().any(literal_pattern),
        _ => false,
    }
}

struct Comparisons<'n> {
    name: &'n str,
    found: bool,
}

impl<'a> Visitor<'a> for Comparisons<'_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Stmt::Match(node) = statement
            && is_name(&node.subject, self.name)
            && node.cases.iter().any(|case| literal_pattern(&case.pattern))
        {
            self.found = true;
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Compare(node) = expression {
            let operands: Vec<&Expr> = node.operands.iter().collect();
            for (pair, operator) in operands.windows(2).zip(node.ops.iter()) {
                let [left, right] = pair else { continue };
                let compared = match operator {
                    CmpOp::Eq | CmpOp::NotEq | CmpOp::In | CmpOp::NotIn => {
                        (is_name(left, self.name) && is_literal_or_collection(right))
                            || (is_name(right, self.name) && left.is_string_literal_expr())
                    }
                    _ => false,
                };
                self.found |= compared;
            }
        }
        visitor::walk_expr(self, expression);
    }
}

struct Rebinding<'n> {
    name: &'n str,
    found: bool,
}

impl<'a> Visitor<'a> for Rebinding<'_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let targets: Vec<&Expr> = match statement {
            Stmt::Assign(node) => node.targets.iter().collect(),
            Stmt::AnnAssign(node) => vec![node.target.as_ref()],
            Stmt::AugAssign(node) => vec![node.target.as_ref()],
            Stmt::For(node) => vec![node.target.as_ref()],
            _ => Vec::new(),
        };
        self.found |= targets.into_iter().any(|target| binds(target, self.name));
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Named(node) = expression {
            self.found |= is_name(&node.target, self.name);
        }
        visitor::walk_expr(self, expression);
    }
}

fn binds(target: &Expr, name: &str) -> bool {
    match target {
        Expr::Name(node) => node.id == name,
        Expr::Tuple(node) => node.elts.iter().any(|item| binds(item, name)),
        Expr::List(node) => node.elts.iter().any(|item| binds(item, name)),
        Expr::Starred(node) => binds(&node.value, name),
        _ => false,
    }
}

/// What one module contributes to the project-wide view of private methods.
struct ModuleFacts<'a> {
    /// The last segment of every class base, such as `Cover` in `devices.Cover`.
    bases: Vec<&'a str>,
    /// The private attribute names the module reads on another receiver than `self` or
    /// `cls`, such as `_move` in `cover._move`. Another class's own `self._move` is a
    /// different method unless that class derives from this one, which `bases` covers.
    private_attributes: HashSet<&'a str>,
    attributes: Vec<&'a ExprAttribute>,
    /// Calls by the range of the expression they call.
    calls: HashMap<TextRange, &'a ExprCall>,
}

impl<'a> ModuleFacts<'a> {
    fn of(parsed: &'a ParsedSource) -> Self {
        let mut collector = Collector {
            bases: Vec::new(),
            attributes: Vec::new(),
            calls: Vec::new(),
        };
        collector.visit_body(&parsed.module().body);
        let private_attributes = collector
            .attributes
            .iter()
            .filter(|item| {
                !matches!(item.value.as_ref(), Expr::Name(receiver) if receiver.id == "self" || receiver.id == "cls")
            })
            .map(|item| item.attr.as_str())
            .filter(|name| name.starts_with('_') && !name.starts_with("__"))
            .collect();
        Self {
            bases: collector.bases,
            private_attributes,
            attributes: collector.attributes,
            calls: collector
                .calls
                .into_iter()
                .map(|call| (call.func.range(), call))
                .collect(),
        }
    }
}

struct Collector<'a> {
    bases: Vec<&'a str>,
    attributes: Vec<&'a ExprAttribute>,
    calls: Vec<&'a ExprCall>,
}

impl<'a> Visitor<'a> for Collector<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Stmt::ClassDef(class) = statement {
            for base in class.bases() {
                if let Some(name) = base_name(base) {
                    self.bases.push(name);
                }
            }
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Attribute(node) => self.attributes.push(node),
            Expr::Call(node) => self.calls.push(node),
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }
}

fn base_name(base: &Expr) -> Option<&str> {
    match base {
        Expr::Name(node) => Some(node.id.as_str()),
        Expr::Attribute(node) => Some(node.attr.as_str()),
        Expr::Subscript(node) => base_name(&node.value),
        _ => None,
    }
}
