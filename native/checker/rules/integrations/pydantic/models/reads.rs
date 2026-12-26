//! Evidence for replacing a mapping with an object. A mapping use anywhere
//! in production outweighs every field read, regardless of traversal order.
use super::Declaration;
use super::records::{Class, Record, Records};
use crate::checker::analysis::bindings::root_name;
use crate::checker::analysis::definitions::Definition;
use crate::checker::rules::structure::StructureContext;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    CmpOp, Comprehension, Expr, ExprCall, ExprContext, Keyword, Operator, Stmt, StmtClassDef,
    StmtFunctionDef,
};
use ruff_text_size::Ranged;
use std::collections::HashMap;

/// Builtins that accept a dictionary but not a model, or see only its keys.
const MAPPING_BUILTINS: [&str; 10] = [
    "builtins.dict",
    "builtins.enumerate",
    "builtins.frozenset",
    "builtins.isinstance",
    "builtins.iter",
    "builtins.len",
    "builtins.list",
    "builtins.set",
    "builtins.sorted",
    "builtins.tuple",
];

const SEQUENCE_BUILTINS: [&str; 4] = [
    "builtins.list",
    "builtins.reversed",
    "builtins.sorted",
    "builtins.tuple",
];

pub(super) struct Read<'a> {
    pub path: &'a str,
    pub line: usize,
    pub key: &'a str,
}

#[derive(Default)]
struct Evidence<'a> {
    read: Option<Read<'a>>,
    mapping: bool,
}

pub(super) fn collect<'a>(
    context: &StructureContext<'a>,
    candidates: &[Declaration<'a>],
) -> Vec<Option<Read<'a>>> {
    if candidates.is_empty() {
        return Vec::new();
    }
    let records = Records::new(context, candidates);
    let modules: Vec<Vec<Evidence<'a>>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (source, parsed))| {
            let mut uses = Uses {
                records: &records,
                module,
                parsed,
                path: &source.path,
                candidates,
                owner: None,
                in_function: false,
                enclosing: Scope::new(),
                names: Scope::new(),
                evidence: candidates.iter().map(|_| Evidence::default()).collect(),
            };
            uses.visit_body(&parsed.module().body);
            uses.evidence
        })
        .collect();
    let mut merged: Vec<Evidence<'a>> = candidates.iter().map(|_| Evidence::default()).collect();
    // The first module in source order names the read.
    for module in modules {
        for (item, found) in merged.iter_mut().zip(module) {
            item.read = item.read.take().or(found.read);
            item.mapping |= found.mapping;
        }
    }
    merged
        .into_iter()
        .map(|item| item.read.filter(|_| !item.mapping))
        .collect()
}

/// What a name refers to. An empty binding hides a name of an outer scope.
#[derive(Clone, Default)]
struct Binding<'a> {
    known: Option<Record>,
    /// Records inside a type with several levels or alternatives. They never prove a read.
    unclear: Vec<usize>,
    /// How many containers enclose the unclear records. Only a bare one is used itself.
    layers: usize,
    class: Option<Class<'a>>,
}

impl<'a> Binding<'a> {
    fn of(known: Option<Record>) -> Self {
        Self {
            known,
            ..Self::default()
        }
    }
}

type Scope<'a> = HashMap<&'a str, Binding<'a>>;

struct Uses<'a, 'b> {
    records: &'b Records<'a, 'b>,
    module: usize,
    parsed: &'a ParsedSource,
    path: &'a str,
    candidates: &'b [Declaration<'a>],
    owner: Option<&'a StmtClassDef>,
    in_function: bool,
    /// The names methods of the current class see. Class attributes are not among them.
    enclosing: Scope<'a>,
    names: Scope<'a>,
    evidence: Vec<Evidence<'a>>,
}

impl<'a> Uses<'a, '_> {
    fn annotated(&self, annotation: &Expr) -> Binding<'a> {
        let known = self.records.annotated(self.module, annotation);
        Binding {
            known,
            unclear: if known.is_none() {
                self.records.mentioned(self.module, annotation)
            } else {
                Vec::new()
            },
            layers: self.records.layers(self.module, annotation),
            class: self
                .records
                .definitions
                .class_definition(self.module, annotation),
        }
    }

    fn value(&self, expr: &Expr) -> Option<Record> {
        match expr {
            Expr::Name(name) => match self.names.get(name.id.as_str()) {
                Some(binding) => binding.known,
                None => self.constant(expr),
            },
            Expr::Subscript(item) => match self.value(&item.value)? {
                Record::Instance(id) if item.slice.is_string_literal_expr() => {
                    Some(Record::Field(id))
                }
                container => container.item(&item.slice),
            },
            Expr::Await(node) => self.value(&node.value),
            Expr::Named(node) => self.value(&node.value),
            Expr::BoolOp(node) => self.agreed(node.values.iter()),
            Expr::If(node) => self.agreed([node.body.as_ref(), node.orelse.as_ref()].into_iter()),
            Expr::Attribute(attr) => match self.member(&attr.value, attr.attr.as_str(), false) {
                Some((module, annotation)) => self.records.annotated(module, annotation),
                None if self.names.contains_key(root_name(expr)?) => None,
                None => self.constant(expr),
            },
            Expr::Call(call) => {
                if let [first, ..] = call.arguments.args.as_ref()
                    && self.is_builtin(call, &SEQUENCE_BUILTINS)
                {
                    return match self.value(first)? {
                        Record::Sequence(id) | Record::Iterable(id) => Some(Record::Sequence(id)),
                        _ => None,
                    };
                }
                if let Expr::Attribute(method) = call.func.as_ref() {
                    let name = method.attr.as_str();
                    if let Some(receiver) = self.value(&method.value) {
                        return receiver.mapping_method(name);
                    }
                    if let Some((module, annotation)) = self.member(&method.value, name, true) {
                        return self.records.annotated(module, annotation);
                    }
                }
                self.records.returned(self.module, &call.func)
            }
            _ => None,
        }
    }

    fn is_builtin(&self, call: &ExprCall, names: &[&str]) -> bool {
        self.records
            .definitions
            .is_one_of(self.module, &call.func, names)
    }

    /// A typed constant, read in its own module or through an import.
    fn constant(&self, expr: &Expr) -> Option<Record> {
        let definitions = self.records.definitions;
        let located = definitions.get(&definitions.attribute_path(self.module, expr)?)?;
        match located.definition {
            Definition::Constant(annotation) => self.records.annotated(located.module, annotation),
            Definition::Value(Expr::Call(call)) => {
                self.records.returned(located.module, &call.func)
            }
            _ => None,
        }
    }

    /// The record that every alternative other than `None` and `{}` supplies.
    fn agreed<'e>(&self, alternatives: impl Iterator<Item = &'e Expr>) -> Option<Record> {
        let mut result = None;
        for item in alternatives {
            if item.is_none_literal_expr()
                || matches!(item, Expr::Dict(dict) if dict.items.is_empty())
            {
                continue;
            }
            let id = self.value(item)?.instance()?;
            if result.is_some_and(|known| known != id) {
                return None;
            }
            result = Some(id);
        }
        result.map(Record::Instance)
    }

    fn member(&self, receiver: &Expr, name: &str, called: bool) -> Option<(usize, &'a Expr)> {
        self.records.member(self.class_of(receiver)?, name, called)
    }

    fn class_of(&self, expr: &Expr) -> Option<Class<'a>> {
        match expr {
            Expr::Name(name) => self.names.get(name.id.as_str())?.class,
            Expr::Attribute(attr) => {
                let (module, annotation) = self.member(&attr.value, attr.attr.as_str(), false)?;
                self.records
                    .definitions
                    .class_definition(module, annotation)
            }
            _ => None,
        }
    }

    /// Records an expression may take out of a value with an unclear type.
    fn unclear(&self, expr: &Expr) -> Vec<usize> {
        match expr {
            Expr::Name(name) => self
                .names
                .get(name.id.as_str())
                .map(|binding| binding.unclear.clone())
                .unwrap_or_default(),
            Expr::Subscript(item) => self.unclear(&item.value),
            Expr::Await(node) => self.unclear(&node.value),
            Expr::Named(node) => self.unclear(&node.value),
            Expr::BoolOp(node) => node.values.iter().flat_map(|v| self.unclear(v)).collect(),
            Expr::If(node) => [&node.body, &node.orelse]
                .into_iter()
                .flat_map(|v| self.unclear(v))
                .collect(),
            Expr::Attribute(attr) => self
                .member(&attr.value, attr.attr.as_str(), false)
                .map(|(module, annotation)| self.records.mentioned(module, annotation))
                .unwrap_or_default(),
            Expr::Call(call) => self.unclear_call(call),
            _ => Vec::new(),
        }
    }

    fn unclear_call(&self, call: &ExprCall) -> Vec<usize> {
        if let Expr::Attribute(method) = call.func.as_ref() {
            let name = method.attr.as_str();
            if let Some((module, annotation)) = self.member(&method.value, name, true) {
                return self.records.mentioned(module, annotation);
            }
            if matches!(name, "get" | "items" | "pop" | "values") {
                return self.unclear(&method.value);
            }
        }
        if let Some((module, function)) = self.records.function(self.module, &call.func) {
            return function
                .returns
                .as_deref()
                .map(|result| self.records.mentioned(module, result))
                .unwrap_or_default();
        }
        let passes_items = [
            "builtins.enumerate",
            "builtins.iter",
            "builtins.next",
            "builtins.zip",
            "copy.copy",
            "copy.deepcopy",
        ];
        if !self.is_builtin(call, &passes_items) && !self.is_builtin(call, &SEQUENCE_BUILTINS) {
            return Vec::new();
        }
        let mut found = Vec::new();
        for argument in &call.arguments.args {
            match self.value(argument) {
                Some(Record::Field(_)) => {}
                Some(value) => found.push(value.record()),
                None => found.extend(self.unclear(argument)),
            }
        }
        found
    }

    fn mapping(&mut self, expr: &Expr) {
        match self.value(expr) {
            Some(Record::Instance(id)) => self.evidence[id].mapping = true,
            Some(_) => {}
            None if self.layers(expr) == 0 => {
                for id in self.unclear(expr) {
                    self.evidence[id].mapping = true;
                }
            }
            None => {}
        }
    }

    /// How many containers still enclose the records of an unclear value.
    fn layers(&self, expr: &Expr) -> usize {
        match expr {
            Expr::Name(name) => self
                .names
                .get(name.id.as_str())
                .map_or(0, |binding| binding.layers),
            Expr::Attribute(attr) => self
                .member(&attr.value, attr.attr.as_str(), false)
                .map_or(0, |(module, annotation)| {
                    self.records.layers(module, annotation)
                }),
            Expr::Await(node) => self.layers(&node.value),
            Expr::Named(node) => self.layers(&node.value),
            Expr::Subscript(item) if item.slice.is_slice_expr() => self.layers(&item.value),
            Expr::Subscript(item) => self.layers(&item.value).saturating_sub(1),
            Expr::BoolOp(node) => node
                .values
                .iter()
                .filter(|value| !self.unclear(value).is_empty())
                .map(|value| self.layers(value))
                .min()
                .unwrap_or(0),
            Expr::If(node) => self.layers(&node.body).min(self.layers(&node.orelse)),
            Expr::Call(call) => self.call_layers(call),
            _ => 0,
        }
    }

    fn call_layers(&self, call: &ExprCall) -> usize {
        if let Expr::Attribute(method) = call.func.as_ref() {
            let name = method.attr.as_str();
            if let Some((module, annotation)) = self.member(&method.value, name, true) {
                return self.records.layers(module, annotation);
            }
            let layers = self.layers(&method.value);
            return if matches!(name, "get" | "pop") {
                layers.saturating_sub(1)
            } else {
                layers
            };
        }
        if let Some((module, function)) = self.records.function(self.module, &call.func) {
            return function
                .returns
                .as_deref()
                .map_or(0, |result| self.records.layers(module, result));
        }
        let [first, ..] = call.arguments.args.as_ref() else {
            return 0;
        };
        let layers = match self.value(first) {
            Some(Record::Instance(_) | Record::Field(_)) => 0,
            Some(_) => 1,
            None => self.layers(first),
        };
        if self.is_builtin(call, &["builtins.next"]) {
            layers.saturating_sub(1)
        } else {
            layers
        }
    }

    fn binding(&self, value: &Expr) -> Binding<'a> {
        let known = self.value(value);
        Binding {
            known,
            unclear: if known.is_none() {
                self.unclear(value)
            } else {
                Vec::new()
            },
            layers: self.layers(value),
            class: match value {
                Expr::Call(call) => self
                    .records
                    .definitions
                    .class_definition(self.module, &call.func),
                _ => self.class_of(value),
            },
        }
    }

    fn bind_item(&mut self, target: &'a Expr, source: &'a Expr) {
        if let Expr::Call(call) = source
            && let [items, ..] = call.arguments.args.as_ref()
            && let Expr::Tuple(pair) = target
            && let [index, value] = pair.elts.as_slice()
            && self.is_builtin(call, &["builtins.enumerate"])
        {
            self.bind_item(value, items);
            self.visit_expr(index);
            return;
        }
        self.mapping(source);
        self.visit_expr(source);
        let known = self.value(source);
        let item = known.and_then(|value| value.iterated(target));
        let unclear = if known.is_none() {
            self.unclear(source)
        } else {
            Vec::new()
        };
        self.visit_expr(target);
        if let Some((name, value)) = item {
            self.names.insert(name, Binding::of(Some(value)));
        } else if !unclear.is_empty() {
            let layers = self.layers(source).saturating_sub(1);
            let targets = match target {
                Expr::Tuple(node) => node.elts.as_slice(),
                single => std::slice::from_ref(single),
            };
            for name in targets.iter().filter_map(Expr::as_name_expr) {
                let binding = Binding {
                    unclear: unclear.clone(),
                    layers,
                    ..Binding::default()
                };
                self.names.insert(name.id.as_str(), binding);
            }
        }
    }

    fn comprehension(&mut self, generators: &'a [Comprehension], expressions: &[&'a Expr]) {
        let names = self.names.clone();
        for generator in generators {
            self.bind_item(&generator.target, &generator.iter);
            for condition in &generator.ifs {
                self.visit_expr(condition);
            }
        }
        for expression in expressions {
            self.visit_expr(expression);
        }
        self.names = names;
    }

    /// The names a nested definition starts with. Methods do not see class attributes.
    fn visible(&self) -> Scope<'a> {
        if self.owner.is_some() {
            self.enclosing.clone()
        } else if self.in_function {
            self.names.clone()
        } else {
            Scope::new()
        }
    }

    fn class(&mut self, class: &'a StmtClassDef) {
        if self.records.is_protocol(self.module, class) {
            for id in self.records.supplied(self.module, class) {
                self.evidence[id].mapping = true;
            }
        }
        let visible = self.visible();
        let enclosing = std::mem::replace(&mut self.enclosing, visible.clone());
        let names = std::mem::replace(&mut self.names, visible);
        let outer = self.owner.replace(class);
        self.visit_body(&class.body);
        self.owner = outer;
        self.names = names;
        self.enclosing = enclosing;
    }

    fn function(&mut self, function: &'a StmtFunctionDef) {
        let visible = self.visible();
        let names = std::mem::replace(&mut self.names, visible);
        let owner = self.owner.take();
        let nested = std::mem::replace(&mut self.in_function, true);
        for (index, item) in function.parameters.iter_non_variadic_params().enumerate() {
            let parameter = &item.parameter;
            let binding = match (parameter.annotation(), owner) {
                (Some(annotation), _) => self.annotated(annotation),
                (None, Some(class)) if index == 0 => Binding {
                    class: Some((self.module, class)),
                    ..Binding::default()
                },
                _ => Binding::default(),
            };
            self.names.insert(parameter.name.as_str(), binding);
        }
        for parameter in [&function.parameters.vararg, &function.parameters.kwarg]
            .into_iter()
            .flatten()
        {
            self.names
                .insert(parameter.name.as_str(), Binding::default());
        }
        self.visit_body(&function.body);
        self.in_function = nested;
        self.owner = owner;
        self.names = names;
    }

    /// A project function that declares a mapping parameter does not accept a model.
    fn arguments(&mut self, call: &ExprCall) {
        let Some((module, function)) = self.records.function(self.module, &call.func) else {
            return;
        };
        let positional = function
            .parameters
            .posonlyargs
            .iter()
            .chain(&function.parameters.args);
        let by_position = call.arguments.args.iter().zip(positional);
        let by_name = call.arguments.keywords.iter().filter_map(|keyword| {
            let name = keyword.arg.as_ref()?.as_str();
            let parameter = function
                .parameters
                .iter_non_variadic_params()
                .find(|item| item.parameter.name.as_str() == name)?;
            Some((&keyword.value, parameter))
        });
        for (argument, item) in by_position.chain(by_name) {
            if item
                .parameter
                .annotation()
                .is_some_and(|annotation| self.records.is_mapping(module, annotation))
            {
                self.mapping(argument);
            }
        }
    }

    fn call(&mut self, call: &'a ExprCall) {
        if let [first, ..] = call.arguments.args.as_ref()
            && self.is_builtin(call, &MAPPING_BUILTINS)
            && let Some(Record::Instance(id)) = self.value(first)
        {
            self.evidence[id].mapping = true;
        }
        self.arguments(call);
        // Model validation can copy nested collections. Preserve writes
        // the caller expects to observe through the original mapping.
        if let Expr::Attribute(method) = call.func.as_ref()
            && matches!(
                method.attr.as_str(),
                "update"
                    | "pop"
                    | "popitem"
                    | "setdefault"
                    | "clear"
                    | "append"
                    | "extend"
                    | "remove"
                    | "add"
            )
            && let Some(Record::Field(id)) = self.value(&method.value)
        {
            self.evidence[id].mapping = true;
        }
    }

    fn subscript(&mut self, id: usize, slice: &'a Expr, node: &Expr, context: ExprContext) {
        if context == ExprContext::Load
            && let Expr::StringLiteral(key) = slice
            && self.candidates[id].fields.contains(key.value.to_str())
        {
            self.evidence[id].read.get_or_insert_with(|| Read {
                path: self.path,
                line: self.parsed.text.line_at(usize::from(node.start())),
                key: key.value.to_str(),
            });
        } else {
            self.evidence[id].mapping = true;
        }
    }
}

impl<'a> Visitor<'a> for Uses<'a, '_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::ClassDef(class) => self.class(class),
            Stmt::FunctionDef(function) => self.function(function),
            Stmt::AnnAssign(node) if let Expr::Name(name) = node.target.as_ref() => {
                visitor::walk_stmt(self, stmt);
                let binding = self.annotated(&node.annotation);
                self.names.insert(name.id.as_str(), binding);
            }
            Stmt::Assign(node) => {
                let binding = self.binding(&node.value);
                visitor::walk_stmt(self, stmt);
                for target in &node.targets {
                    if let Expr::Name(name) = target {
                        self.names.insert(name.id.as_str(), binding.clone());
                    }
                }
            }
            Stmt::AugAssign(node) => {
                if node.op == Operator::BitOr {
                    self.mapping(&node.target);
                }
                visitor::walk_stmt(self, stmt);
            }
            Stmt::For(node) => {
                self.bind_item(&node.target, &node.iter);
                self.visit_body(&node.body);
                self.visit_body(&node.orelse);
            }
            _ => visitor::walk_stmt(self, stmt),
        }
    }

    fn visit_keyword(&mut self, keyword: &'a Keyword) {
        if keyword.arg.is_none() {
            self.mapping(&keyword.value);
        }
        visitor::walk_keyword(self, keyword);
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        match expr {
            Expr::Name(name) if name.ctx != ExprContext::Load => {
                self.names.insert(name.id.as_str(), Binding::default());
            }
            Expr::Named(named) if let Expr::Name(name) = named.target.as_ref() => {
                let binding = self.binding(&named.value);
                self.visit_expr(&named.value);
                self.names.insert(name.id.as_str(), binding);
                return;
            }
            Expr::Subscript(item) => match self.value(&item.value) {
                Some(Record::Field(id)) if item.ctx != ExprContext::Load => {
                    self.evidence[id].mapping = true;
                }
                Some(Record::Instance(id)) => self.subscript(id, &item.slice, expr, item.ctx),
                _ => {}
            },
            Expr::Call(call) => self.call(call),
            Expr::Attribute(attr)
                if matches!(
                    attr.attr.as_str(),
                    "items"
                        | "keys"
                        | "values"
                        | "get"
                        | "update"
                        | "pop"
                        | "popitem"
                        | "setdefault"
                        | "clear"
                        | "copy"
                ) =>
            {
                self.mapping(&attr.value);
            }
            Expr::BinOp(node) if node.op == Operator::BitOr => {
                self.mapping(&node.left);
                self.mapping(&node.right);
            }
            Expr::Dict(dict) => {
                for item in &dict.items {
                    if item.key.is_none() {
                        self.mapping(&item.value);
                    }
                }
            }
            Expr::Compare(compare) => {
                for (op, right) in compare.ops.iter().zip(compare.comparators()) {
                    if matches!(op, CmpOp::In | CmpOp::NotIn) {
                        self.mapping(right);
                    }
                }
            }
            Expr::ListComp(comp) => return self.comprehension(&comp.generators, &[&comp.elt]),
            Expr::SetComp(comp) => return self.comprehension(&comp.generators, &[&comp.elt]),
            Expr::Generator(comp) => return self.comprehension(&comp.generators, &[&comp.elt]),
            Expr::DictComp(comp) => {
                if let Some(key) = &comp.key {
                    return self.comprehension(&comp.generators, &[key, &comp.value]);
                }
                return self.comprehension(&comp.generators, &[&comp.value]);
            }
            Expr::Lambda(_) => return,
            _ => {}
        }
        visitor::walk_expr(self, expr);
    }
}
