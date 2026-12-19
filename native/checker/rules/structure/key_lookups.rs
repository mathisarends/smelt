//! modeling/excess-literal-key-lookups: calls that fill named arguments with
//! `mapping.get("key")` reads of one mapping.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{BindingCounts, dotted_name};
use crate::checker::analysis::definitions::{Definition, Definitions};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    BoolOp, Expr, ExprCall, Operator, Parameter, Stmt, StmtClassDef, StmtFunctionDef,
};
use ruff_text_size::{Ranged, TextSize};
use serde_json::{Value, json};

const MIN_ARGUMENTS: usize = 3;
const MIN_KEYS: usize = 3;
/// Aliases a mapping annotation may pass through.
const MAX_HOPS: usize = 8;
const MAPPINGS: [&str; 11] = [
    "builtins.dict",
    "typing.Dict",
    "typing.Mapping",
    "typing.MutableMapping",
    "typing.DefaultDict",
    "typing.OrderedDict",
    "collections.abc.Mapping",
    "collections.abc.MutableMapping",
    "collections.OrderedDict",
    "collections.defaultdict",
    "types.MappingProxyType",
];
const CONSTRUCTORS: [&str; 3] = [
    "builtins.dict",
    "collections.defaultdict",
    "collections.OrderedDict",
];

/// Why a receiver is known to be a mapping.
#[derive(Clone, Copy)]
enum Evidence {
    Annotation,
    Display,
    Comprehension,
    Constructor,
    /// The value side of a loop over a mapping whose values are mappings.
    Loop,
}

impl Evidence {
    fn as_str(self) -> &'static str {
        match self {
            Self::Annotation => "annotation",
            Self::Display => "display",
            Self::Comprehension => "comprehension",
            Self::Constructor => "constructor",
            Self::Loop => "loop",
        }
    }
}

/// `receiver.get("key")` in a keyword argument.
struct Lookup<'a> {
    argument: &'a str,
    key: &'a str,
    start: TextSize,
}

struct Receiver<'a> {
    name: &'a str,
    evidence: Evidence,
    lookups: Vec<Lookup<'a>>,
}

struct Assembly<'a> {
    call: &'a ExprCall,
    receivers: Vec<Receiver<'a>>,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (file, parsed))| {
            let mut finder = Finder {
                definitions,
                module,
                functions: Vec::new(),
                classes: Vec::new(),
                found: Vec::new(),
            };
            finder.visit_body(&parsed.module().body);
            finder
                .found
                .into_iter()
                .map(|assembly| finding(file, parsed, &assembly))
        })
        .collect()
}

fn finding(file: &SourceFile, parsed: &ParsedSource, assembly: &Assembly<'_>) -> StructureFinding {
    let callee = dotted_name(&assembly.call.func).unwrap_or_else(|| "the call".to_owned());
    let mut arguments: Vec<&str> = Vec::new();
    let mut receivers: Vec<Value> = Vec::new();
    for receiver in &assembly.receivers {
        let mut keys: Vec<&str> = Vec::new();
        for lookup in &receiver.lookups {
            if !arguments.contains(&lookup.argument) {
                arguments.push(lookup.argument);
            }
            if !keys.contains(&lookup.key) {
                keys.push(lookup.key);
            }
        }
        let lookups: Vec<Value> = receiver
            .lookups
            .iter()
            .map(|lookup| {
                json!({
                    "argument": lookup.argument,
                    "key": lookup.key,
                    "line": parsed.text.position(usize::from(lookup.start)).0,
                })
            })
            .collect();
        receivers.push(json!({
            "name": receiver.name,
            "evidence": receiver.evidence.as_str(),
            "keys": keys,
            "lookups": lookups,
        }));
    }
    let names: Vec<&str> = assembly.receivers.iter().map(|item| item.name).collect();
    let joined = joined(&names);
    let (line, column) = parsed.text.position(usize::from(assembly.call.start()));
    StructureFinding {
        message: format!(
            "{} arguments of {callee} read fixed keys from {joined} with get()",
            arguments.len()
        ),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: json!({
            "callee": callee,
            "arguments": arguments.len(),
            "receivers": receivers,
            "automatic_rewrite": false,
        }),
        hint: format!(
            "A misspelled key yields None. Name the keys of {joined} once, in a model or dataclass that decodes the input, and read its fields; keep unknown keys, aliases and the fallback order there."
        ),
        ..StructureFinding::default()
    }
}

/// `a`, `a and b` or `a, b and c`.
pub(super) fn joined(names: &[&str]) -> String {
    match names.split_last() {
        Some((last, rest)) if !rest.is_empty() => format!("{} and {last}", rest.join(", ")),
        _ => names.concat(),
    }
}

struct Finder<'a, 'd> {
    definitions: &'d Definitions<'a>,
    module: usize,
    functions: Vec<&'a StmtFunctionDef>,
    classes: Vec<&'a StmtClassDef>,
    found: Vec<Assembly<'a>>,
}

impl<'a> Finder<'a, '_> {
    fn assembly(&self, call: &'a ExprCall) -> Option<Assembly<'a>> {
        let function = self.functions.last().copied()?;
        let mut receivers: Vec<(&'a str, Vec<Lookup<'a>>)> = Vec::new();
        for keyword in &call.arguments.keywords {
            let Some(argument) = &keyword.arg else {
                continue;
            };
            let mut reads = Vec::new();
            lookups(&keyword.value, &mut reads);
            for (receiver, key, start) in reads {
                let lookup = Lookup {
                    argument: argument.as_str(),
                    key,
                    start,
                };
                match receivers.iter_mut().find(|(name, _)| *name == receiver) {
                    Some((_, known)) => known.push(lookup),
                    None => receivers.push((receiver, vec![lookup])),
                }
            }
        }
        let scope = Scope {
            definitions: self.definitions,
            module: self.module,
            function,
            class: self.classes.last().copied(),
        };
        let receivers: Vec<Receiver<'a>> = receivers
            .into_iter()
            .filter(|(_, lookups)| {
                distinct(lookups.iter().map(|lookup| lookup.argument)) >= MIN_ARGUMENTS
                    && distinct(lookups.iter().map(|lookup| lookup.key)) >= MIN_KEYS
            })
            .filter_map(|(name, lookups)| {
                let evidence = scope.evidence(name)?;
                Some(Receiver {
                    name,
                    evidence,
                    lookups,
                })
            })
            .collect();
        (!receivers.is_empty()).then_some(Assembly { call, receivers })
    }
}

impl<'a> Visitor<'a> for Finder<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(node) => {
                self.functions.push(node);
                visitor::walk_stmt(self, statement);
                self.functions.pop();
            }
            Stmt::ClassDef(node) => {
                self.classes.push(node);
                visitor::walk_stmt(self, statement);
                self.classes.pop();
            }
            _ => visitor::walk_stmt(self, statement),
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression
            && call.arguments.keywords.len() >= MIN_ARGUMENTS
            && let Some(assembly) = self.assembly(call)
        {
            self.found.push(assembly);
        }
        visitor::walk_expr(self, expression);
    }
}

/// The `name.get("key")` reads in `value`, through `or` and calls that only wrap them.
///
/// `name["key"]` is not read: it raises on a misspelled key instead of yielding None.
/// Comprehensions, lambdas and other nested scopes are not read.
fn lookups<'a>(value: &'a Expr, found: &mut Vec<(&'a str, &'a str, TextSize)>) {
    match value {
        Expr::BoolOp(node) if node.op == BoolOp::Or => {
            for operand in &node.values {
                lookups(operand, found);
            }
        }
        Expr::Call(node) => {
            if let Expr::Attribute(method) = node.func.as_ref()
                && method.attr.as_str() == "get"
                && let Expr::Name(receiver) = method.value.as_ref()
            {
                if let Some(Expr::StringLiteral(key)) = node.arguments.args.first() {
                    found.push((receiver.id.as_str(), key.value.to_str(), node.start()));
                }
                return;
            }
            if let [argument] = &*node.arguments.args
                && node.arguments.keywords.is_empty()
            {
                lookups(argument, found);
            }
        }
        _ => {}
    }
}

fn distinct<'a>(names: impl Iterator<Item = &'a str>) -> usize {
    let mut known: Vec<&str> = Vec::new();
    for name in names {
        if !known.contains(&name) {
            known.push(name);
        }
    }
    known.len()
}

/// The function a call runs in, with what its names are known to hold.
struct Scope<'a, 'd> {
    definitions: &'d Definitions<'a>,
    module: usize,
    function: &'a StmtFunctionDef,
    class: Option<&'a StmtClassDef>,
}

impl<'a> Scope<'a, '_> {
    /// Why `name` holds a mapping, if every binding in the function says so.
    fn evidence(&self, name: &str) -> Option<Evidence> {
        let declared = match self.parameter(name) {
            Some(parameter) => Some(
                self.is_mapping(parameter.annotation.as_deref()?)
                    .then_some(Evidence::Annotation)?,
            ),
            None => None,
        };
        let assigned: Vec<Evidence> = own_statements(&self.function.body)
            .into_iter()
            .filter_map(|statement| self.bound_to(statement, name))
            .collect();
        let bound = BindingCounts::direct_of_statements(&self.function.body).get(name);
        (assigned.len() == bound)
            .then(|| declared.or_else(|| assigned.first().copied()))
            .flatten()
    }

    /// The evidence of a statement that binds `name`.
    fn bound_to(&self, statement: &'a Stmt, name: &str) -> Option<Evidence> {
        match statement {
            Stmt::Assign(node) => {
                let [target] = node.targets.as_slice() else {
                    return None;
                };
                if !is_name(target, name) {
                    return None;
                }
                match node.value.as_ref() {
                    Expr::Dict(_) => Some(Evidence::Display),
                    Expr::DictComp(_) => Some(Evidence::Comprehension),
                    Expr::Call(call)
                        if self
                            .definitions
                            .is_one_of(self.module, &call.func, &CONSTRUCTORS) =>
                    {
                        Some(Evidence::Constructor)
                    }
                    _ => None,
                }
            }
            Stmt::AnnAssign(node) if is_name(&node.target, name) => self
                .is_mapping(&node.annotation)
                .then_some(Evidence::Annotation),
            Stmt::For(node) => {
                let Expr::Call(call) = node.iter.as_ref() else {
                    return None;
                };
                let Expr::Attribute(method) = call.func.as_ref() else {
                    return None;
                };
                let value = match (method.attr.as_str(), node.target.as_ref()) {
                    ("values", target) if is_name(target, name) => true,
                    ("items", Expr::Tuple(pair)) => {
                        matches!(pair.elts.as_slice(), [_, value] if is_name(value, name))
                    }
                    _ => false,
                };
                if !value || !call.arguments.is_empty() {
                    return None;
                }
                let (module, values) = self.values(&method.value)?;
                mapping(self.definitions, module, values, 0)
                    .is_some()
                    .then_some(Evidence::Loop)
            }
            _ => None,
        }
    }

    /// The declared type of the values in the mapping `expression` names.
    fn values(&self, expression: &Expr) -> Option<(usize, &'a Expr)> {
        let annotation =
            match expression {
                Expr::Name(node) => {
                    let name = node.id.as_str();
                    match self.parameter(name) {
                        Some(parameter) => parameter.annotation.as_deref()?,
                        None => own_statements(&self.function.body).into_iter().find_map(
                            |statement| match statement {
                                Stmt::AnnAssign(node) if is_name(&node.target, name) => {
                                    Some(node.annotation.as_ref())
                                }
                                _ => None,
                            },
                        )?,
                    }
                }
                Expr::Attribute(node) if is_name(&node.value, "self") => {
                    field_annotation(self.class?, node.attr.as_str())?
                }
                _ => return None,
            };
        let (module, value) = mapping(self.definitions, self.module, annotation, 0)?;
        Some((module, value?))
    }

    fn is_mapping(&self, annotation: &'a Expr) -> bool {
        mapping(self.definitions, self.module, annotation, 0).is_some()
    }

    fn parameter(&self, name: &str) -> Option<&'a Parameter> {
        let parameters = &self.function.parameters;
        parameters
            .posonlyargs
            .iter()
            .chain(&parameters.args)
            .chain(&parameters.kwonlyargs)
            .map(|item| &item.parameter)
            .find(|parameter| parameter.name.as_str() == name)
    }
}

/// Whether `annotation` declares a mapping, with the type of its values if it names one.
///
/// Unions, `Optional` and project aliases are followed. `Any` and `object` may hold a
/// mapping but do not say so.
pub(super) fn mapping<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    annotation: &'a Expr,
    depth: usize,
) -> Option<(usize, Option<&'a Expr>)> {
    if depth > MAX_HOPS {
        return None;
    }
    match annotation {
        Expr::BinOp(union) if union.op == Operator::BitOr => {
            mapping(definitions, module, &union.left, depth + 1)
                .or_else(|| mapping(definitions, module, &union.right, depth + 1))
        }
        Expr::Subscript(item)
            if definitions.is_one_of(module, annotation, &["typing.Optional"]) =>
        {
            mapping(definitions, module, &item.slice, depth + 1)
        }
        Expr::Name(_) | Expr::Attribute(_) | Expr::Subscript(_) => {
            if definitions.is_one_of(module, annotation, &MAPPINGS) {
                let value = match annotation {
                    Expr::Subscript(item) => match item.slice.as_ref() {
                        Expr::Tuple(pair) => match pair.elts.as_slice() {
                            [_, value] => Some(value),
                            _ => None,
                        },
                        _ => None,
                    },
                    _ => None,
                };
                return Some((module, value));
            }
            let located = definitions.get(&definitions.qualified(module, annotation)?)?;
            match located.definition {
                Definition::Value(value) => mapping(definitions, located.module, value, depth + 1),
                _ => None,
            }
        }
        _ => None,
    }
}

/// The statements of a function that run in its own scope, nested blocks included.
pub(super) fn own_statements(body: &[Stmt]) -> Vec<&Stmt> {
    let mut walker = OwnStatements { found: Vec::new() };
    walker.visit_body(body);
    walker.found
}

struct OwnStatements<'a> {
    found: Vec<&'a Stmt>,
}

impl<'a> Visitor<'a> for OwnStatements<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if matches!(statement, Stmt::FunctionDef(_) | Stmt::ClassDef(_)) {
            return;
        }
        self.found.push(statement);
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}

/// The annotation of `field` in the class body or of `self.field` in one of its methods.
fn field_annotation<'a>(class: &'a StmtClassDef, field: &str) -> Option<&'a Expr> {
    class.body.iter().find_map(|statement| match statement {
        Stmt::AnnAssign(node) if is_name(&node.target, field) => Some(node.annotation.as_ref()),
        Stmt::FunctionDef(method) => {
            own_statements(&method.body)
                .into_iter()
                .find_map(|statement| match statement {
                    Stmt::AnnAssign(node) => match node.target.as_ref() {
                        Expr::Attribute(target)
                            if target.attr.as_str() == field && is_name(&target.value, "self") =>
                        {
                            Some(node.annotation.as_ref())
                        }
                        _ => None,
                    },
                    _ => None,
                })
        }
        _ => None,
    })
}

pub(super) fn is_name(expression: &Expr, name: &str) -> bool {
    matches!(expression, Expr::Name(node) if node.id.as_str() == name)
}
