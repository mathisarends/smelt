//! Find the uses that an option would break. Only a typed receiver proves a write.
//! A value that may hold the record can stop an edit and back an explicit `frozen=False`.
//! It needs a trace from the class to the receiver: a field name alone is no evidence.
use super::members::{self, ClassId, Target, mentions};
use super::{Conflicts, Instance, dataclass_decorator};
use crate::checker::analysis::bindings::{FileBindings, dotted_tail, root_name};
use crate::checker::analysis::definitions::{Definition, Definitions};
use crate::checker::analysis::instances::Value;
use crate::checker::analysis::nodes::all_classes;
use crate::checker::rules::structure::StructureContext;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    Comprehension, Expr, ExprContext, Parameters, Pattern, Stmt, StmtClassDef, StmtFunctionDef,
    StmtIf, StmtMatch,
};
use ruff_text_size::Ranged;
use std::collections::{HashMap, HashSet};

type Found = HashMap<ClassId, Conflicts>;

/// Collect the first incompatible uses in source order.
pub(super) fn conflicts(context: &StructureContext<'_>) -> Found {
    let definitions = context.definitions();
    let surfaces: Vec<Surface<'_>> = context
        .sources
        .par_iter()
        .map(|(_, parsed)| {
            let mut surface = Surface::default();
            surface.visit_body(&parsed.module().body);
            surface
        })
        .collect();
    let fields: HashSet<&str> = surfaces
        .iter()
        .flat_map(|surface| surface.fields.iter().copied())
        .collect();
    let modules: Vec<Found> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (source, parsed))| {
            let mut uses = InstanceUses {
                module,
                path: &source.path,
                bindings: FileBindings::new(parsed),
                definitions,
                speculative: !surfaces[module].stored.is_disjoint(&fields),
                owner: None,
                in_function: false,
                enclosing: Scope::new(),
                names: Scope::new(),
                found: Found::new(),
            };
            uses.visit_body(&parsed.module().body);
            uses.found
        })
        .collect();
    let mut found = Found::new();
    for (id, uses) in modules.into_iter().flatten() {
        found.entry(id).or_default().adopt(&uses);
    }
    share_between_relatives(context, &mut found);
    found
}

/// Python rejects a frozen dataclass below or above a mutable one, so a write to one
/// class decides for every dataclass it inherits from or that inherits from it.
fn share_between_relatives(context: &StructureContext<'_>, found: &mut Found) {
    if found.is_empty() {
        return;
    }
    let definitions = context.definitions();
    let mut related = Vec::new();
    for (module, (_, parsed)) in context.sources.iter().enumerate() {
        for class in all_classes(parsed.module()) {
            if class.bases().is_empty() || dataclass_decorator(class).is_none() {
                continue;
            }
            let child = Target::new((module, class));
            related.extend(
                child
                    .lineage(definitions)
                    .into_iter()
                    .skip(1)
                    .filter(|parent| dataclass_decorator(parent.class).is_some())
                    .map(|parent| (child.id(), parent.id())),
            );
        }
    }
    let mut changed = true;
    while changed {
        changed = false;
        for &(child, parent) in &related {
            for (from, to) in [(child, parent), (parent, child)] {
                let Some(uses) = found.get(&from) else {
                    continue;
                };
                let writes = Conflicts {
                    dictionary: None,
                    ..uses.clone()
                };
                changed |= found.entry(to).or_default().adopt(&writes);
            }
        }
    }
}

/// The names that decide whether a module can hold an unproven write.
#[derive(Default)]
struct Surface<'a> {
    fields: HashSet<&'a str>,
    stored: HashSet<&'a str>,
}

impl<'a> Visitor<'a> for Surface<'a> {
    fn visit_stmt(&mut self, node: &'a Stmt) {
        if let Stmt::ClassDef(class) = node
            && dataclass_decorator(class).is_some()
        {
            self.fields.extend(class.body.iter().filter_map(|stmt| {
                let field = stmt.as_ann_assign_stmt()?;
                Some(field.target.as_name_expr()?.id.as_str())
            }));
        }
        visitor::walk_stmt(self, node);
    }

    fn visit_expr(&mut self, node: &'a Expr) {
        if let Expr::Attribute(attr) = node
            && attr.ctx != ExprContext::Load
        {
            self.stored.insert(attr.attr.as_str());
        }
        visitor::walk_expr(self, node);
    }
}

/// What a name refers to. An empty binding hides a name of an outer scope.
#[derive(Clone, Default)]
struct Binding<'a> {
    known: Option<Instance<'a>>,
    /// Records that may arrive here through a call, a branch or an unclear type.
    possible: Vec<Target<'a>>,
    /// An annotation still constrains the values of later assignments.
    declared: Option<Target<'a>>,
}

impl<'a> Binding<'a> {
    fn declared(known: Option<Instance<'a>>, possible: Vec<Target<'a>>) -> Self {
        Self {
            known,
            possible,
            declared: known.map(Value::record),
        }
    }

    fn admit(&mut self, targets: impl IntoIterator<Item = Target<'a>>) {
        for target in targets {
            if self.possible.iter().all(|item| item.id() != target.id()) {
                self.possible.push(target);
            }
        }
    }

    /// Combine the bindings two paths leave behind.
    fn join(&mut self, other: Self) {
        self.admit(other.possible);
        self.declared = self.declared.or(other.declared);
        match (self.known, other.known) {
            (None, known) => self.known = known,
            (Some(known), Some(value)) if known.record().id() != value.record().id() => {
                self.admit([value.record()]);
            }
            _ => {}
        }
    }
}

type Scope<'a> = HashMap<&'a str, Binding<'a>>;

fn join<'a>(scope: &mut Scope<'a>, other: Scope<'a>) {
    for (name, binding) in other {
        scope.entry(name).or_default().join(binding);
    }
}

struct InstanceUses<'a, 'b> {
    module: usize,
    path: &'a str,
    bindings: FileBindings<'a>,
    definitions: &'b Definitions<'a>,
    /// Whether the module stores an attribute named like a dataclass field.
    speculative: bool,
    owner: Option<&'a StmtClassDef>,
    in_function: bool,
    /// The names methods of the current class see. Class attributes are not among them.
    enclosing: Scope<'a>,
    names: Scope<'a>,
    found: Found,
}

impl<'a> InstanceUses<'a, '_> {
    fn value(&self, expr: &Expr) -> Option<Instance<'a>> {
        match expr {
            Expr::Name(name) => match self.names.get(name.id.as_str()) {
                Some(binding) => binding.known,
                None => self.constant(expr),
            },
            Expr::Subscript(item) => self.value(&item.value)?.item(&item.slice),
            Expr::Await(node) => self.value(&node.value),
            Expr::Named(node) => self.value(&node.value),
            Expr::BoolOp(node) => self.agreed(node.values.iter()),
            Expr::If(node) => self.agreed([node.body.as_ref(), node.orelse.as_ref()].into_iter()),
            Expr::Call(call)
                if matches!(call.func.as_ref(), Expr::Name(name) if name.id.as_str() == "super")
                    && call.arguments.is_empty()
                    && self.bindings.unshadowed(&["super"]).contains_key("super") =>
            {
                let owner = self.names.get("self")?.known?.instance()?;
                let [base] = owner.class.bases() else {
                    return None;
                };
                let parent = self.definitions.class_definition(owner.module, base)?;
                Some(Value::Instance(Target::new(parent)))
            }
            Expr::Attribute(attr) => match self.value(&attr.value) {
                Some(owner) => {
                    owner
                        .instance()?
                        .member(self.definitions, attr.attr.as_str(), false)
                }
                None => self.constant(expr),
            },
            Expr::Call(call)
                if let Expr::Attribute(method) = call.func.as_ref()
                    && let Some(receiver) = self.value(&method.value) =>
            {
                if let Some(instance) = receiver.instance() {
                    instance.member(self.definitions, method.attr.as_str(), true)
                } else {
                    receiver.mapping_method(method.attr.as_str())
                }
            }
            _ => members::constructed(self.definitions, self.module, expr),
        }
    }

    /// A module-level value, read in its own module or through an import.
    fn constant(&self, expr: &Expr) -> Option<Instance<'a>> {
        if self.names.contains_key(root_name(expr)?) {
            return None;
        }
        let name = self.definitions.attribute_path(self.module, expr)?;
        let located = self.definitions.get(&name)?;
        match located.definition {
            Definition::Constant(annotation) => {
                members::annotated(self.definitions, located.module, annotation)
            }
            Definition::Value(value) => {
                members::constructed(self.definitions, located.module, value)
            }
            _ => None,
        }
    }

    /// The instance that every alternative other than `None` supplies.
    fn agreed<'e>(&self, alternatives: impl Iterator<Item = &'e Expr>) -> Option<Instance<'a>> {
        let mut result: Option<Target<'a>> = None;
        for item in alternatives.filter(|item| !item.is_none_literal_expr()) {
            let target = self.value(item)?.instance()?;
            if result.is_some_and(|known| known.id() != target.id()) {
                return None;
            }
            result = Some(target);
        }
        result.map(Value::Instance)
    }

    fn possible(&self, expr: &Expr) -> Vec<Target<'a>> {
        let mut found = Vec::new();
        if self.speculative {
            let uses = self;
            Possible {
                uses,
                found: &mut found,
            }
            .visit_expr(expr);
        }
        found
    }

    fn mentioned(&self, annotation: &Expr) -> Vec<Target<'a>> {
        let mut found = Vec::new();
        if self.speculative {
            mentions(self.definitions, self.module, annotation, None, &mut found);
        }
        found
    }

    fn annotated(&self, annotation: &Expr) -> Binding<'a> {
        let known = members::annotated(self.definitions, self.module, annotation);
        let possible = if known.is_none() {
            self.mentioned(annotation)
        } else {
            Vec::new()
        };
        Binding::declared(known, possible)
    }

    fn binding(&self, value: &Expr) -> Binding<'a> {
        let known = self.value(value);
        let mut binding = Binding {
            known,
            ..Binding::default()
        };
        if known.is_none() || value.is_name_expr() {
            binding.admit(self.possible(value));
        }
        binding
    }

    /// The names an assignment binds, resolved before their old values disappear.
    fn assigned(&self, target: &'a Expr, value: &'a Expr) -> Vec<(&'a str, Binding<'a>)> {
        match (target, value) {
            (Expr::Name(name), _) => vec![(name.id.as_str(), self.binding(value))],
            (Expr::Tuple(targets), Expr::Tuple(values))
                if targets.elts.len() == values.elts.len()
                    && !targets.elts.iter().any(Expr::is_starred_expr) =>
            {
                targets
                    .elts
                    .iter()
                    .zip(&values.elts)
                    .flat_map(|(target, value)| self.assigned(target, value))
                    .collect()
            }
            (Expr::Tuple(_) | Expr::List(_) | Expr::Starred(_), _) => {
                Self::unpacked(target, &self.possible(value))
            }
            _ => Vec::new(),
        }
    }

    fn unpacked(target: &'a Expr, possible: &[Target<'a>]) -> Vec<(&'a str, Binding<'a>)> {
        match target {
            Expr::Name(name) => {
                let mut binding = Binding::default();
                binding.admit(possible.iter().copied());
                vec![(name.id.as_str(), binding)]
            }
            Expr::Starred(node) => Self::unpacked(&node.value, possible),
            Expr::Tuple(node) => Self::unpacked_all(&node.elts, possible),
            Expr::List(node) => Self::unpacked_all(&node.elts, possible),
            _ => Vec::new(),
        }
    }

    fn unpacked_all(targets: &'a [Expr], possible: &[Target<'a>]) -> Vec<(&'a str, Binding<'a>)> {
        targets
            .iter()
            .flat_map(|item| Self::unpacked(item, possible))
            .collect()
    }

    fn iterated(&self, target: &'a Expr, iterable: &Expr) -> Vec<(&'a str, Binding<'a>)> {
        let source = self.value(iterable);
        if let Some((name, known)) = source.and_then(|value| value.iterated(target)) {
            let binding = Binding {
                known: Some(known),
                ..Binding::default()
            };
            return vec![(name, binding)];
        }
        if matches!(source, Some(Value::Mapping(_))) {
            return Vec::new();
        }
        Self::unpacked(target, &self.possible(iterable))
    }

    fn bind(&mut self, bindings: Vec<(&'a str, Binding<'a>)>) {
        for (name, mut binding) in bindings {
            if let Some(declared) = self.names.get(name).and_then(|old| old.declared) {
                binding.declared = Some(declared);
                if binding.known.is_none() {
                    binding.admit([declared]);
                }
            }
            self.names.insert(name, binding);
        }
    }

    /// Rebinding hides the old value. An annotation remains true for the new one.
    fn forget(&mut self, name: &'a str) {
        self.bind(vec![(name, Binding::default())]);
    }

    fn parameters(&mut self, parameters: &'a Parameters, owner: Option<Receiver<'a>>) {
        for (index, item) in parameters.iter_non_variadic_params().enumerate() {
            let parameter = &item.parameter;
            let binding = match (index, owner) {
                (0, Some(Receiver::Instance(target))) => Binding {
                    known: Some(Value::Instance(target)),
                    ..Binding::default()
                },
                (0, Some(Receiver::Class(target))) => Binding {
                    possible: vec![target],
                    ..Binding::default()
                },
                _ => parameter
                    .annotation()
                    .map(|annotation| self.annotated(annotation))
                    .unwrap_or_default(),
            };
            self.names.insert(parameter.name.as_str(), binding);
        }
        let variadic = [
            (&parameters.vararg, Value::Sequence as fn(_) -> _),
            (&parameters.kwarg, Value::Mapping),
        ];
        for (parameter, collect) in variadic {
            let Some(parameter) = parameter else { continue };
            let known = parameter
                .annotation()
                .and_then(|item| members::annotated(self.definitions, self.module, item))
                .and_then(Value::instance)
                .map(collect);
            self.names.insert(
                parameter.name.as_str(),
                Binding::declared(known, Vec::new()),
            );
        }
    }

    fn function(&mut self, function: &'a StmtFunctionDef) {
        let owner = self.owner.take();
        let scope = if owner.is_some() {
            self.enclosing.clone()
        } else if self.in_function {
            self.names.clone()
        } else {
            Scope::new()
        };
        let names = std::mem::replace(&mut self.names, scope);
        let nested = std::mem::replace(&mut self.in_function, true);
        let receiver = owner.and_then(|class| {
            let target = Target::new((self.module, class));
            let decorated = |name| {
                function
                    .decorator_list
                    .iter()
                    .any(|item| dotted_tail(&item.expression) == name)
            };
            if decorated("staticmethod") {
                None
            } else if decorated("classmethod") {
                Some(Receiver::Class(target))
            } else {
                Some(Receiver::Instance(target))
            }
        });
        self.parameters(&function.parameters, receiver);
        self.visit_body(&function.body);
        self.in_function = nested;
        self.names = names;
        self.owner = owner;
    }

    fn class(&mut self, class: &'a StmtClassDef) {
        let visible = if self.owner.is_some() {
            self.enclosing.clone()
        } else if self.in_function {
            self.names.clone()
        } else {
            Scope::new()
        };
        let enclosing = std::mem::replace(&mut self.enclosing, visible.clone());
        let names = std::mem::replace(&mut self.names, visible);
        let outer = self.owner.replace(class);
        self.visit_body(&class.body);
        self.owner = outer;
        self.names = names;
        self.enclosing = enclosing;
    }

    /// Visit alternatives that start from the same names and may each be the one that runs.
    fn alternatives(&mut self, suites: impl Iterator<Item = &'a [Stmt]>, exhaustive: bool) {
        let before = self.names.clone();
        let mut merged = (!exhaustive).then(|| before.clone());
        for suite in suites {
            self.names.clone_from(&before);
            self.visit_body(suite);
            let after = std::mem::take(&mut self.names);
            match &mut merged {
                Some(scope) => join(scope, after),
                None => merged = Some(after),
            }
        }
        self.names = merged.unwrap_or(before);
    }

    fn conditional(&mut self, node: &'a StmtIf) {
        self.visit_expr(&node.test);
        for clause in &node.elif_else_clauses {
            if let Some(test) = &clause.test {
                self.visit_expr(test);
            }
        }
        let exhaustive = node
            .elif_else_clauses
            .last()
            .is_some_and(|clause| clause.test.is_none());
        let suites = std::iter::once(node.body.as_slice()).chain(
            node.elif_else_clauses
                .iter()
                .map(|clause| clause.body.as_slice()),
        );
        self.alternatives(suites, exhaustive);
    }

    fn matched(&mut self, node: &'a StmtMatch) {
        self.visit_expr(&node.subject);
        let before = self.names.clone();
        let mut merged = before.clone();
        for case in &node.cases {
            self.names.clone_from(&before);
            let mut captures = Captures::default();
            captures.visit_pattern(&case.pattern);
            let mut classes = self.possible(&node.subject);
            for class in captures.classes {
                classes.extend(self.mentioned(class));
            }
            for name in captures.names {
                self.forget(name);
                self.admit(name, classes.iter().copied());
            }
            if let Expr::Name(subject) = node.subject.as_ref() {
                self.admit(subject.id.as_str(), classes);
            }
            if let Some(guard) = &case.guard {
                self.visit_expr(guard);
            }
            self.visit_body(&case.body);
            join(&mut merged, std::mem::take(&mut self.names));
        }
        self.names = merged;
    }

    fn admit(&mut self, name: &'a str, targets: impl IntoIterator<Item = Target<'a>>) {
        if let Some(binding) = self.names.get_mut(name) {
            binding.admit(targets);
        }
    }

    /// A comprehension keeps its loop variables to itself.
    fn comprehension(&mut self, generators: &'a [Comprehension], node: &'a Expr) {
        let names = self.names.clone();
        for generator in generators {
            let items = self.iterated(&generator.target, &generator.iter);
            self.bind(items);
        }
        visitor::walk_expr(self, node);
        self.names = names;
    }

    fn receiver(expr: &Expr) -> String {
        match expr {
            Expr::Name(name) => name.id.to_string(),
            Expr::Attribute(attr) => format!("{}.{}", Self::receiver(&attr.value), attr.attr),
            Expr::Subscript(item) => format!("{}[...]", Self::receiver(&item.value)),
            Expr::Call(call) => format!("{}(...)", Self::receiver(&call.func)),
            _ => "...".to_owned(),
        }
    }

    fn location(&self, node: &Expr) -> String {
        let line = self.bindings.parsed.text.line_at(usize::from(node.start()));
        format!("{}:{line}", self.path)
    }

    fn access(&self, node: &Expr) -> String {
        format!("{} at {}", Self::receiver(node), self.location(node))
    }

    /// Record a use of `name` on a value whose class is known.
    fn used(&mut self, node: &Expr, target: Target<'a>, name: &str, write: bool) {
        let access = self.access(node);
        let lineage = target.lineage(self.definitions);
        let declared = lineage.iter().any(|class| class.declares(name));
        if write {
            // A frozen base also rejects writes to its own fields on a subclass.
            for (depth, class) in lineage.iter().enumerate() {
                if depth == 0 || class.declares(name) {
                    let uses = self.found.entry(class.id()).or_default();
                    uses.write.get_or_insert_with(|| access.clone());
                }
            }
        }
        if name == "__dict__" || !declared {
            let uses = self.found.entry(target.id()).or_default();
            uses.dictionary.get_or_insert(access);
        }
    }

    fn maybe_written(&mut self, node: &Expr, receiver: &Expr, name: &str) {
        let known = self.value(receiver).map(|value| value.record().id());
        for target in self.possible(receiver) {
            if known == Some(target.id()) {
                continue;
            }
            for class in target.lineage(self.definitions) {
                if class.declares(name) {
                    let access = self.access(node);
                    let uses = self.found.entry(class.id()).or_default();
                    uses.possible_write.get_or_insert(access);
                }
            }
        }
    }
}

#[derive(Clone, Copy)]
enum Receiver<'a> {
    Instance(Target<'a>),
    Class(Target<'a>),
}

impl<'a> Visitor<'a> for InstanceUses<'a, '_> {
    fn visit_stmt(&mut self, node: &'a Stmt) {
        match node {
            Stmt::ClassDef(class) => self.class(class),
            Stmt::FunctionDef(function) => {
                self.function(function);
                self.forget(function.name.as_str());
            }
            Stmt::AnnAssign(binding) if let Expr::Name(name) = binding.target.as_ref() => {
                visitor::walk_stmt(self, node);
                let declared = self.annotated(&binding.annotation);
                self.names.insert(name.id.as_str(), declared);
            }
            Stmt::Assign(binding) => {
                let bound: Vec<_> = binding
                    .targets
                    .iter()
                    .flat_map(|target| self.assigned(target, &binding.value))
                    .collect();
                visitor::walk_stmt(self, node);
                self.bind(bound);
            }
            Stmt::For(loop_) => {
                self.visit_expr(&loop_.iter);
                let items = self.iterated(&loop_.target, &loop_.iter);
                let before = self.names.clone();
                self.visit_expr(&loop_.target);
                self.bind(items);
                self.visit_body(&loop_.body);
                self.visit_body(&loop_.orelse);
                join(&mut self.names, before);
            }
            Stmt::With(with) => {
                for item in &with.items {
                    self.visit_expr(&item.context_expr);
                    if let Some(target) = &item.optional_vars {
                        let entered = Self::unpacked(target, &self.possible(&item.context_expr));
                        self.visit_expr(target);
                        self.bind(entered);
                    }
                }
                self.visit_body(&with.body);
            }
            Stmt::If(node) => self.conditional(node),
            Stmt::Match(node) => self.matched(node),
            Stmt::While(_) | Stmt::Try(_) => {
                let before = self.names.clone();
                visitor::walk_stmt(self, node);
                join(&mut self.names, before);
            }
            _ => visitor::walk_stmt(self, node),
        }
    }

    fn visit_expr(&mut self, node: &'a Expr) {
        match node {
            Expr::Name(name) if name.ctx != ExprContext::Load => self.forget(name.id.as_str()),
            Expr::Named(named) => {
                let bound = self.assigned(&named.target, &named.value);
                visitor::walk_expr(self, node);
                self.bind(bound);
            }
            Expr::Attribute(attr) => {
                let write = attr.ctx != ExprContext::Load;
                let name = attr.attr.as_str();
                if !write && name != "__dict__" {
                    return visitor::walk_expr(self, node);
                }
                if let Some(target) = self.value(&attr.value).and_then(Value::instance) {
                    self.used(node, target, name, write);
                }
                if write && self.speculative {
                    self.maybe_written(node, &attr.value, name);
                }
                visitor::walk_expr(self, node);
            }
            Expr::Call(call)
                if matches!(call.func.as_ref(), Expr::Name(name) if name.id.as_str() == "vars")
                    && let [receiver] = call.arguments.args.as_ref()
                    && let Some(target) = self.value(receiver).and_then(Value::instance)
                    && self.bindings.unshadowed(&["vars"]).contains_key("vars") =>
            {
                let access = format!(
                    "vars({}) at {}",
                    Self::receiver(receiver),
                    self.location(node)
                );
                self.found
                    .entry(target.id())
                    .or_default()
                    .dictionary
                    .get_or_insert(access);
            }
            Expr::Call(call)
                if matches!(call.func.as_ref(), Expr::Name(name) if name.id.as_str() == "isinstance")
                    && let [Expr::Name(value), types] = call.arguments.args.as_ref() =>
            {
                let classes = self.mentioned(types);
                self.admit(value.id.as_str(), classes);
            }
            Expr::ListComp(comp) => self.comprehension(&comp.generators, node),
            Expr::SetComp(comp) => self.comprehension(&comp.generators, node),
            Expr::Generator(comp) => self.comprehension(&comp.generators, node),
            Expr::DictComp(comp) => self.comprehension(&comp.generators, node),
            Expr::Lambda(_) => {}
            _ => visitor::walk_expr(self, node),
        }
    }
}

/// The records an expression names or passes on.
struct Possible<'a, 'b, 'c> {
    uses: &'c InstanceUses<'a, 'b>,
    found: &'c mut Vec<Target<'a>>,
}

impl<'e> Visitor<'e> for Possible<'_, '_, '_> {
    fn visit_expr(&mut self, expr: &'e Expr) {
        let uses = self.uses;
        let known = uses.value(expr);
        self.found.extend(known.map(Value::record));
        match expr {
            Expr::Name(name) => match uses.names.get(name.id.as_str()) {
                Some(binding) => self.found.extend(&binding.possible),
                None if known.is_none() => {
                    mentions(uses.definitions, uses.module, expr, None, self.found);
                }
                None => {}
            },
            _ if known.is_some() => {}
            Expr::Attribute(attr) => {
                let name = attr.attr.as_str();
                if let Some(owner) = uses.value(&attr.value).and_then(Value::instance) {
                    owner.possible_member(uses.definitions, name, self.found);
                    return;
                }
                if root_name(expr).is_some_and(|root| !uses.names.contains_key(root)) {
                    mentions(uses.definitions, uses.module, expr, None, self.found);
                    return;
                }
                let start = self.found.len();
                self.visit_expr(&attr.value);
                for index in start..self.found.len() {
                    let owner = self.found[index];
                    owner.possible_member(uses.definitions, name, self.found);
                }
            }
            Expr::Lambda(_) => {}
            _ => visitor::walk_expr(self, expr),
        }
    }
}

#[derive(Default)]
struct Captures<'a> {
    names: Vec<&'a str>,
    classes: Vec<&'a Expr>,
}

impl<'a> Visitor<'a> for Captures<'a> {
    fn visit_pattern(&mut self, pattern: &'a Pattern) {
        match pattern {
            Pattern::MatchAs(node) => self.names.extend(node.name.as_ref().map(|n| n.as_str())),
            Pattern::MatchStar(node) => self.names.extend(node.name.as_ref().map(|n| n.as_str())),
            Pattern::MatchClass(node) => self.classes.push(&node.cls),
            _ => {}
        }
        visitor::walk_pattern(self, pattern);
    }
}
