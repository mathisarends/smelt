//! modeling/parallel-mapping-fields: mapping fields of one class that a method reads with the
//! same key and that every method changes together.
use super::key_lookups::{is_name, joined, mapping, own_statements};
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::nodes::all_classes;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Comprehension, Expr, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::{Ranged, TextSize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

/// Methods that fill the fields of a new instance.
const INITIALIZERS: [&str; 2] = ["__init__", "__post_init__"];

/// How a method changes a mapping field.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Change {
    /// `self.field[key] = value`
    Set,
    /// `self.field.setdefault(key, value)`, which keeps an entry that exists.
    SetDefault,
    /// `del self.field[key]`, `pop` or `popitem`
    Remove,
    Update,
    Clear,
    /// `self.field = value`
    Replace,
}

/// One use of a field with a key that the method binds once.
struct Access<'a> {
    field: &'a str,
    method: &'a str,
    key: &'a str,
    start: TextSize,
}

/// What one method does to the mapping fields of its class.
struct MethodUse<'a> {
    name: &'a str,
    accesses: Vec<Access<'a>>,
    changes: BTreeMap<&'a str, BTreeSet<Change>>,
}

struct Parallel<'a> {
    class: &'a StmtClassDef,
    /// Each field with where it is declared, in source order.
    fields: Vec<(&'a str, TextSize)>,
    accesses: Vec<Access<'a>>,
    /// The methods that change every one of the fields.
    changed_in: Vec<&'a str>,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (file, parsed))| {
            all_classes(parsed.module())
                .into_iter()
                .flat_map(move |class| parallel(definitions, module, class))
                .map(|item| finding(file, parsed, &item))
        })
        .collect()
}

fn finding(file: &SourceFile, parsed: &ParsedSource, item: &Parallel<'_>) -> StructureFinding {
    let line = |start: TextSize| parsed.text.position(usize::from(start)).0;
    let names: Vec<&str> = item.fields.iter().map(|(name, _)| *name).collect();
    let fields: Vec<Value> = item
        .fields
        .iter()
        .map(|(name, start)| json!({"name": name, "line": line(*start)}))
        .collect();
    let accesses: Vec<Value> = item
        .accesses
        .iter()
        .map(|access| {
            json!({
                "field": access.field,
                "method": access.method,
                "key": access.key,
                "line": line(access.start),
            })
        })
        .collect();
    let (row, column) = parsed.text.position(usize::from(item.fields[0].1));
    let joined = joined(&names);
    StructureFinding {
        message: format!(
            "{joined} of {} use the same key in {}, and the same methods change them",
            item.class.name, item.accesses[0].method
        ),
        path: file.path.clone(),
        position: Some((row, column + 1)),
        source_module: Some(file.module.clone()),
        expected: json!({
            "class": item.class.name.as_str(),
            "fields": fields,
            "accesses": accesses,
            "changed_in": item.changed_in,
            "automatic_rewrite": false,
        }),
        hint: format!(
            "If the entries of {joined} share a lifetime, store one record per key in a single mapping; keep independent caches and secondary indexes separate."
        ),
        ..StructureFinding::default()
    }
}

fn parallel<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    class: &'a StmtClassDef,
) -> Vec<Parallel<'a>> {
    let fields = mapping_fields(definitions, module, class);
    if fields.len() < 2 {
        return Vec::new();
    }
    let names: Vec<&str> = fields.iter().map(|(name, _)| *name).collect();
    let methods: Vec<MethodUse<'a>> = class
        .body
        .iter()
        .filter_map(|statement| match statement {
            Stmt::FunctionDef(method) => Some(method_use(method, &names)),
            _ => None,
        })
        .collect();
    let mut groups: Vec<BTreeSet<&str>> = Vec::new();
    for method in &methods {
        let mut by_key: BTreeMap<&str, BTreeSet<&str>> = BTreeMap::new();
        for access in &method.accesses {
            by_key.entry(access.key).or_default().insert(access.field);
        }
        for together in by_key.into_values() {
            let mut alike: BTreeMap<_, BTreeSet<&str>> = BTreeMap::new();
            for field in together {
                let profile = profile(&methods, field);
                if !profile.is_empty() {
                    alike.entry(profile).or_default().insert(field);
                }
            }
            groups.extend(alike.into_values().filter(|group| group.len() > 1));
        }
    }
    groups.sort();
    groups.dedup();
    let largest: Vec<&BTreeSet<&str>> = groups
        .iter()
        .filter(|group| {
            !groups
                .iter()
                .any(|other| other.len() > group.len() && group.is_subset(other))
        })
        .collect();
    largest
        .into_iter()
        .map(|group| {
            let declared: Vec<(&str, TextSize)> = fields
                .iter()
                .copied()
                .filter(|(name, _)| group.contains(name))
                .collect();
            let first = declared[0].0;
            Parallel {
                class,
                accesses: evidence(&methods, group),
                changed_in: profile(&methods, first)
                    .into_iter()
                    .map(|(method, _)| methods[method].name)
                    .collect(),
                fields: declared,
            }
        })
        .collect()
}

/// The accesses that use two or more fields of `group` with one key in one method.
fn evidence<'a>(methods: &[MethodUse<'a>], group: &BTreeSet<&str>) -> Vec<Access<'a>> {
    let mut found = Vec::new();
    for method in methods {
        for access in &method.accesses {
            let shared = method.accesses.iter().any(|other| {
                other.key == access.key
                    && other.field != access.field
                    && group.contains(other.field)
            });
            if shared && group.contains(access.field) {
                found.push(Access { ..*access });
            }
        }
    }
    found
}

/// How each method outside the initializers changes `field`, by its position in the class.
fn profile<'m>(methods: &'m [MethodUse<'_>], field: &str) -> Vec<(usize, &'m BTreeSet<Change>)> {
    methods
        .iter()
        .enumerate()
        .filter(|(_, method)| !INITIALIZERS.contains(&method.name))
        .filter_map(|(index, method)| Some((index, method.changes.get(field)?)))
        .collect()
}

/// The fields annotated as mappings in the class body or on `self` in a method.
fn mapping_fields<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    class: &'a StmtClassDef,
) -> Vec<(&'a str, TextSize)> {
    let mut found: Vec<(&str, TextSize)> = Vec::new();
    let mut add = |target: Option<&'a str>, annotation: &'a Expr, start: TextSize| {
        if let Some(name) = target
            && mapping(definitions, module, annotation, 0).is_some()
            && !found.iter().any(|(known, _)| *known == name)
        {
            found.push((name, start));
        }
    };
    for statement in &class.body {
        match statement {
            Stmt::AnnAssign(node) => {
                let name = match node.target.as_ref() {
                    Expr::Name(target) => Some(target.id.as_str()),
                    _ => None,
                };
                add(name, &node.annotation, node.start());
            }
            Stmt::FunctionDef(method) => {
                for statement in own_statements(&method.body) {
                    if let Stmt::AnnAssign(node) = statement {
                        add(self_field(&node.target), &node.annotation, node.start());
                    }
                }
            }
            _ => {}
        }
    }
    found
}

fn method_use<'a>(method: &'a StmtFunctionDef, fields: &[&str]) -> MethodUse<'a> {
    let mut uses = Uses {
        fields,
        keyed: Vec::new(),
        changes: BTreeMap::new(),
    };
    uses.visit_body(&method.body);
    let bound = BindingCounts::direct_of_statements(&method.body);
    let parameters = &method.parameters;
    let accesses = uses
        .keyed
        .into_iter()
        .filter(|(_, key, _)| {
            let parameter = parameters
                .posonlyargs
                .iter()
                .chain(&parameters.args)
                .chain(&parameters.kwonlyargs)
                .any(|item| item.parameter.name.as_str() == *key);
            bound.get(key) + usize::from(parameter) == 1
        })
        .map(|(field, key, start)| Access {
            field,
            method: method.name.as_str(),
            key,
            start,
        })
        .collect();
    MethodUse {
        name: method.name.as_str(),
        accesses,
        changes: uses.changes,
    }
}

struct Uses<'a, 'f> {
    fields: &'f [&'f str],
    /// Field, key name and position of every use with a plain name as the key.
    keyed: Vec<(&'a str, &'a str, TextSize)>,
    changes: BTreeMap<&'a str, BTreeSet<Change>>,
}

impl<'a> Uses<'a, '_> {
    fn field(&self, expression: &'a Expr) -> Option<&'a str> {
        self_field(expression).filter(|name| self.fields.contains(name))
    }

    fn change(&mut self, field: &'a str, change: Change) {
        self.changes.entry(field).or_default().insert(change);
    }

    fn assigned(&mut self, target: &'a Expr) {
        match target {
            Expr::Tuple(node) => node.elts.iter().for_each(|item| self.assigned(item)),
            Expr::List(node) => node.elts.iter().for_each(|item| self.assigned(item)),
            Expr::Subscript(node) => {
                if let Some(field) = self.field(&node.value) {
                    self.change(field, Change::Set);
                }
            }
            _ => {
                if let Some(field) = self.field(target) {
                    self.change(field, Change::Replace);
                }
            }
        }
    }

    /// `for key, value in self.field.items()` binds the key of the field.
    fn items(&mut self, target: &'a Expr, iterated: &'a Expr) {
        let Expr::Call(call) = iterated else {
            return;
        };
        if let Expr::Attribute(method) = call.func.as_ref()
            && method.attr.as_str() == "items"
            && let Some(field) = self.field(&method.value)
            && let Expr::Tuple(pair) = target
            && let [Expr::Name(key), _] = pair.elts.as_slice()
        {
            self.keyed.push((field, key.id.as_str(), iterated.start()));
        }
    }
}

impl<'a> Visitor<'a> for Uses<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::Assign(node) => node.targets.iter().for_each(|item| self.assigned(item)),
            Stmt::AnnAssign(node) if node.value.is_some() => self.assigned(&node.target),
            Stmt::AugAssign(node) => self.assigned(&node.target),
            Stmt::For(node) => self.items(&node.target, &node.iter),
            Stmt::Delete(node) => {
                for target in &node.targets {
                    if let Expr::Subscript(item) = target
                        && let Some(field) = self.field(&item.value)
                    {
                        self.change(field, Change::Remove);
                    }
                }
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_comprehension(&mut self, comprehension: &'a Comprehension) {
        self.items(&comprehension.target, &comprehension.iter);
        visitor::walk_comprehension(self, comprehension);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Subscript(node) => {
                if let Some(field) = self.field(&node.value)
                    && let Expr::Name(key) = node.slice.as_ref()
                {
                    self.keyed.push((field, key.id.as_str(), node.start()));
                }
            }
            Expr::Call(node) => {
                if let Expr::Attribute(method) = node.func.as_ref()
                    && let Some(field) = self.field(&method.value)
                {
                    let name = method.attr.as_str();
                    let change = match name {
                        "setdefault" => Some(Change::SetDefault),
                        "pop" | "popitem" => Some(Change::Remove),
                        "update" => Some(Change::Update),
                        "clear" => Some(Change::Clear),
                        _ => None,
                    };
                    if let Some(change) = change {
                        self.change(field, change);
                    }
                    if matches!(name, "get" | "pop" | "setdefault")
                        && let Some(Expr::Name(key)) = node.arguments.args.first()
                    {
                        self.keyed.push((field, key.id.as_str(), node.start()));
                    }
                }
            }
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }
}

/// The attribute name of `self.name`.
fn self_field(expression: &Expr) -> Option<&str> {
    match expression {
        Expr::Attribute(node) if is_name(&node.value, "self") => Some(node.attr.as_str()),
        _ => None,
    }
}
