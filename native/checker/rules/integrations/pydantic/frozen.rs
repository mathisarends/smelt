//! Shallow freezing still permits mutation of a collection stored in a model field.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, dotted_name, qualified_name,
};
use crate::checker::analysis::definitions::MAX_HOPS;
use crate::checker::analysis::namespace::{Namespace, resolve_export};
use crate::checker::analysis::nodes::{assigned_call, parse_eval};
use crate::checker::files::SourceFile;
use crate::checker::rules::frozen_collections::mutable_collection;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ModModule, Stmt, StmtAnnAssign, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::cell::RefCell;
use std::collections::{HashMap, HashSet};

const CONFIG_TYPES: [&str; 4] = [
    "pydantic.ConfigDict",
    "pydantic.config.ConfigDict",
    "pydantic_settings.SettingsConfigDict",
    "pydantic_settings.main.SettingsConfigDict",
];
/// The library classes a model can start from, by the modules that hold them.
const ROOTS: [(&str, &str); 4] = [
    ("pydantic", "BaseModel"),
    ("pydantic.main", "BaseModel"),
    ("pydantic_settings", "BaseSettings"),
    ("pydantic_settings.main", "BaseSettings"),
];
const TYPE_ALIASES: [&str; 2] = ["typing.TypeAlias", "typing_extensions.TypeAlias"];

/// What a project module binds at its top level.
struct Module<'a> {
    names: Namespace,
    /// The value of each uniquely bound type alias. A generic alias depends on its
    /// arguments, and a recursive one, such as a JSON value, has no immutable spelling.
    aliases: HashMap<&'a str, &'a Expr>,
}

/// Only unconditional, uniquely bound imports can carry a freeze through a facade.
fn module<'a>(file: &SourceFile, module: &'a ModModule) -> Module<'a> {
    let counts = BindingCounts::new(module, Coverage::Full);
    let mut names = namespace(file, module, &counts);
    let mut aliases = HashMap::new();
    if counts.get("*") == 0 {
        for (name, value) in module
            .body
            .iter()
            .filter_map(|item| type_alias(item, &names.imported))
        {
            if counts.get(name) == 1 && !mentions(value, name) {
                names.defined.insert(name.to_owned());
                aliases.insert(name, value);
            }
        }
    }
    Module { names, aliases }
}

/// Whether `value` refers to `name`, also inside a quoted type.
fn mentions(value: &Expr, name: &str) -> bool {
    struct Search<'n> {
        name: &'n str,
        found: bool,
    }
    impl<'a> Visitor<'a> for Search<'_> {
        fn visit_expr(&mut self, expression: &'a Expr) {
            match expression {
                Expr::Name(node) => self.found |= node.id.as_str() == self.name,
                Expr::StringLiteral(text) => {
                    self.found |= parse_eval(text.value.to_str())
                        .is_some_and(|parsed| mentions(parsed.expr(), self.name));
                }
                _ => visitor::walk_expr(self, expression),
            }
        }
    }
    let mut search = Search { name, found: false };
    search.visit_expr(value);
    search.found
}

/// The name and value of a `type` statement, an explicit `TypeAlias` or a plain
/// assignment, whose value may be a type.
fn type_alias<'a>(
    statement: &'a Stmt,
    bindings: &HashMap<String, String>,
) -> Option<(&'a str, &'a Expr)> {
    let (target, value) = match statement {
        Stmt::TypeAlias(node) if node.type_params.is_none() => (&node.name, &node.value),
        Stmt::AnnAssign(node)
            if qualified_name(&node.annotation, bindings)
                .is_some_and(|name| TYPE_ALIASES.contains(&name.as_str())) =>
        {
            (&node.target, node.value.as_ref()?)
        }
        Stmt::Assign(node) => {
            let [Expr::Name(target)] = node.targets.as_slice() else {
                return None;
            };
            return Some((target.id.as_str(), &node.value));
        }
        _ => return None,
    };
    Some((target.as_name_expr()?.id.as_str(), value))
}

fn namespace(file: &SourceFile, module: &ModModule, counts: &BindingCounts<'_>) -> Namespace {
    let mut names = Namespace {
        imported: HashMap::new(),
        defined: HashSet::new(),
    };
    if counts.get("*") != 0 {
        return names;
    }
    for (name, target) in direct_import_bindings(module, &file.module, file.is_package) {
        if counts.get(name) == 1 {
            names.imported.insert(name.to_owned(), target);
        }
    }
    for name in ["list", "dict", "set"] {
        if counts.get(name) == 0 {
            names
                .imported
                .insert(name.to_owned(), format!("builtins.{name}"));
        }
    }
    for class in module.body.iter().filter_map(Stmt::as_class_def_stmt) {
        if counts.get(class.name.as_str()) == 1 {
            names.defined.insert(class.name.to_string());
        }
    }
    names
}

/// The project class each base names; `None` when one is external or unresolved.
fn bases(
    class: &StmtClassDef,
    module: &str,
    namespaces: &HashMap<&str, Namespace>,
) -> Option<Vec<String>> {
    let names = namespaces.get(module)?;
    if !names.defined.contains(class.name.as_str())
        || !class.keywords().is_empty()
        || !class.decorator_list.is_empty()
    {
        return None;
    }
    class
        .bases()
        .iter()
        .map(|base| {
            let (owner, name) = defined_at(base, module, namespaces)?;
            Some(format!("{owner}.{name}"))
        })
        .collect()
}

/// The module that defines what `expression` names in `module`, and its name there.
fn defined_at(
    expression: &Expr,
    module: &str,
    namespaces: &HashMap<&str, Namespace>,
) -> Option<(String, String)> {
    let (owner, name) = match expression {
        Expr::Name(name) => resolve_export(module, name.id.as_str(), namespaces)?,
        Expr::Attribute(attr) => {
            let owner = qualified_name(&attr.value, &namespaces.get(module)?.imported)?;
            resolve_export(&owner, attr.attr.as_str(), namespaces)?
        }
        _ => return None,
    };
    Some((owner, name?))
}

/// The names and type aliases of the project's modules.
struct Types<'a> {
    namespaces: HashMap<&'a str, Namespace>,
    aliases: HashMap<&'a str, HashMap<&'a str, &'a Expr>>,
}

/// A mutable collection that a field annotation names.
struct Mutable {
    kind: String,
    alternative: &'static str,
    /// The alias in the annotation that hides the collection, as written.
    alias: Option<String>,
}

impl Types<'_> {
    /// The first mutable collection `annotation` names in `module`, also behind aliases.
    fn mutable(&self, annotation: &Expr, module: &str) -> Option<Mutable> {
        let used = RefCell::new(None);
        let (kind, alternative) = mutable_collection(
            annotation,
            &self.namespaces[module].imported,
            true,
            &|name| {
                let found = self.behind_alias(name, module, MAX_HOPS)?;
                *used.borrow_mut() = dotted_name(name);
                Some(found)
            },
        )?;
        Some(Mutable {
            kind,
            alternative,
            alias: used.into_inner(),
        })
    }

    fn behind_alias(
        &self,
        name: &Expr,
        module: &str,
        hops: usize,
    ) -> Option<(String, &'static str)> {
        let hops = hops.checked_sub(1)?;
        let (owner, name) = defined_at(name, module, &self.namespaces)?;
        let value = self.aliases.get(owner.as_str())?.get(name.as_str())?;
        let bindings = &self.namespaces[owner.as_str()].imported;
        mutable_collection(value, bindings, true, &|name| {
            self.behind_alias(name, &owner, hops)
        })
    }
}

/// The `frozen` value of a model's configuration.
#[derive(Clone, Copy, PartialEq)]
enum Freeze {
    Unset,
    Off,
    On,
}

/// A mutable field, by the class that declares it and its place in the class body.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
struct Declaration {
    class: usize,
    statement: usize,
}

struct Class<'a> {
    file: &'a SourceFile,
    parsed: &'a ParsedSource,
    node: &'a StmtClassDef,
    bases: Vec<String>,
}

impl Class<'_> {
    fn name(&self) -> String {
        format!("{}.{}", self.file.module, self.node.name)
    }
}

/// What a class passes on to its subclasses.
struct Resolved<'a> {
    /// Whether the class descends from `BaseModel`.
    model: bool,
    freeze: Freeze,
    /// Annotated names. `None` is not a mutable field, or bases disagree about it.
    fields: HashMap<&'a str, Option<Declaration>>,
}

impl<'a> Resolved<'a> {
    /// Pydantic merges `model_config` over the direct bases from left to right, so
    /// the last base that sets `frozen` wins.
    fn merged(bases: &[&Self]) -> Self {
        let mut merged = Self {
            model: bases.iter().any(|base| base.model),
            freeze: Freeze::Unset,
            fields: HashMap::new(),
        };
        for base in bases {
            if base.freeze != Freeze::Unset {
                merged.freeze = base.freeze;
            }
            for (name, declaration) in &base.fields {
                merged
                    .fields
                    .entry(name)
                    .and_modify(|known| {
                        if known != declaration {
                            *known = None;
                        }
                    })
                    .or_insert(*declaration);
            }
        }
        merged
    }
}

/// The class's own `frozen` value over the inherited one; `None` when it is unclear.
fn freeze(
    class: &StmtClassDef,
    bindings: &HashMap<String, String>,
    inherited: &Resolved<'_>,
) -> Option<Freeze> {
    let counts = BindingCounts::direct_of_statements(&class.body);
    // A legacy inner Config can override the inherited model configuration.
    if counts.get("Config") != 0 {
        return None;
    }
    match counts.get("model_config") {
        0 => return Some(inherited.freeze),
        // Python inherits the configuration of a plain mixin without merging it.
        1 if inherited.model => (),
        _ => return None,
    }
    let (_, call) = class
        .body
        .iter()
        .filter_map(assigned_call)
        .find(|(name, _)| *name == "model_config")?;
    if !qualified_name(&call.func, bindings)
        .is_some_and(|name| CONFIG_TYPES.contains(&name.as_str()))
        || !call.arguments.args.is_empty()
    {
        return None;
    }
    let mut result = inherited.freeze;
    for kw in &call.arguments.keywords {
        if kw.arg.as_ref()?.as_str() == "frozen" {
            let Expr::BooleanLiteral(value) = &kw.value else {
                return None;
            };
            result = if value.value { Freeze::On } else { Freeze::Off };
        }
    }
    Some(result)
}

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let modules: Vec<_> = context
        .sources
        .par_iter()
        .map(|(file, parsed)| (file.module.as_str(), module(file, parsed.module())))
        .collect();
    let mut namespaces = HashMap::new();
    let mut aliases = HashMap::new();
    for (name, module) in modules {
        namespaces.insert(name, module.names);
        aliases.insert(name, module.aliases);
    }
    let mut roots = HashMap::new();
    for (library, class) in ROOTS {
        if namespaces.contains_key(library) {
            continue;
        }
        namespaces.insert(
            library,
            Namespace {
                imported: HashMap::new(),
                defined: HashSet::from([class.to_owned()]),
            },
        );
        roots.insert(
            format!("{library}.{class}"),
            Resolved {
                model: true,
                freeze: Freeze::Unset,
                fields: HashMap::new(),
            },
        );
    }
    let classes = classes(context, &namespaces);
    let types = Types {
        namespaces,
        aliases,
    };
    let resolved = resolve(&classes, &types, roots);
    findings(&classes, &types, &resolved)
}

/// Top-level classes whose bases are all project classes or known roots, in source order.
fn classes<'a>(
    context: &StructureContext<'a>,
    namespaces: &HashMap<&str, Namespace>,
) -> Vec<Class<'a>> {
    let mut found = Vec::new();
    for &(file, parsed) in context.sources {
        for node in parsed
            .module()
            .body
            .iter()
            .filter_map(Stmt::as_class_def_stmt)
        {
            if let Some(bases) = bases(node, &file.module, namespaces) {
                found.push(Class {
                    file,
                    parsed,
                    node,
                    bases,
                });
            }
        }
    }
    found
}

/// Resolve each class after all its bases, so unknown bases and cycles never
/// establish a state.
fn resolve<'a>(
    classes: &[Class<'a>],
    types: &Types<'_>,
    mut resolved: HashMap<String, Resolved<'a>>,
) -> HashMap<String, Resolved<'a>> {
    let mut children: HashMap<&str, Vec<usize>> = HashMap::new();
    for (index, class) in classes.iter().enumerate() {
        for base in &class.bases {
            children.entry(base).or_default().push(index);
        }
    }
    let known = |class: &Class<'_>, resolved: &HashMap<String, Resolved<'_>>| {
        class.bases.iter().all(|base| resolved.contains_key(base))
    };
    let mut ready: Vec<usize> = (0..classes.len())
        .filter(|&index| known(&classes[index], &resolved))
        .collect();
    while let Some(index) = ready.pop() {
        let class = &classes[index];
        let name = class.name();
        let subclasses = children.get(name.as_str());
        let bases: Vec<_> = class
            .bases
            .iter()
            .filter_map(|base| resolved.get(base))
            .collect();
        let mut state = Resolved::merged(&bases);
        // Most plain classes are nobody's mixin.
        if !state.model && subclasses.is_none() {
            continue;
        }
        let module = class.file.module.as_str();
        let bindings = &types.namespaces[module].imported;
        let Some(freeze) = freeze(class.node, bindings, &state) else {
            continue;
        };
        state.freeze = freeze;
        for (statement, name, field) in annotated_fields(class.node) {
            let mutable = types.mutable(&field.annotation, module).is_some();
            let declaration = mutable.then_some(Declaration {
                class: index,
                statement,
            });
            state.fields.insert(name, declaration);
        }
        resolved.insert(name, state);
        for &child in subclasses.into_iter().flatten() {
            if known(&classes[child], &resolved) {
                ready.push(child);
            }
        }
    }
    resolved
}

/// Report a field where it is declared, once: on the frozen class itself, or for the
/// first frozen class with several bases that inherits it from one that is not frozen.
fn findings(
    classes: &[Class<'_>],
    types: &Types<'_>,
    resolved: &HashMap<String, Resolved<'_>>,
) -> Vec<StructureFinding> {
    let frozen: Vec<_> = classes
        .iter()
        .map(|class| {
            resolved
                .get(&class.name())
                .filter(|state| state.model && state.freeze == Freeze::On)
        })
        .collect();
    let mut found = Vec::new();
    let mut inherited = HashSet::new();
    for (index, class) in classes.iter().enumerate() {
        let Some(state) = frozen[index] else {
            continue;
        };
        for (_, _, field) in annotated_fields(class.node) {
            found.extend(finding(class, class, field, types));
        }
        if class.bases.len() < 2 {
            continue;
        }
        for declaration in state.fields.values().flatten() {
            let owner = &classes[declaration.class];
            if frozen[declaration.class].is_none()
                && inherited.insert(*declaration)
                && let Stmt::AnnAssign(field) = &owner.node.body[declaration.statement]
            {
                found.extend(finding(class, owner, field, types));
            }
        }
    }
    found
}

/// The annotated names of a class body that can be model fields, with their place.
fn annotated_fields(class: &StmtClassDef) -> impl Iterator<Item = (usize, &str, &StmtAnnAssign)> {
    class.body.iter().enumerate().filter_map(|(place, item)| {
        let field = item.as_ann_assign_stmt()?;
        let name = field.target.as_name_expr()?.id.as_str();
        (!name.starts_with('_') && name != "model_config").then_some((place, name, field))
    })
}

/// The finding for a field of `owner` that makes the frozen `model` mutable.
fn finding(
    model: &Class<'_>,
    owner: &Class<'_>,
    field: &StmtAnnAssign,
    types: &Types<'_>,
) -> Option<StructureFinding> {
    let name = field.target.as_name_expr()?.id.as_str();
    let Mutable {
        kind,
        alternative,
        alias,
    } = types.mutable(&field.annotation, &owner.file.module)?;
    let mut contents = format!("mutable {} contents", kind.trim_start_matches("builtins."));
    if let Some(alias) = &alias {
        contents.push_str(&format!(" behind the alias {alias}"));
    }
    let (class, declared_by) = (model.node.name.as_str(), owner.node.name.as_str());
    let mut expected = json!({"class": class, "field": name, "mutable_type": kind});
    if let Some(alias) = alias {
        expected["alias"] = json!(alias);
    }
    let message = if std::ptr::eq(model, owner) {
        format!("Frozen model {class}.{name} contains {contents}")
    } else {
        expected["declared_by"] = json!(declared_by);
        format!("Frozen model {class} inherits {declared_by}.{name} with {contents}")
    };
    let advice = match kind.as_str() {
        // Validation already copies the input, so the copy a dataclass needs is not
        // worth the serializer that a MappingProxyType requires here.
        "builtins.dict" => {
            "Mapping[K, V]: Pydantic copies the input and a type checker rejects \
             writes, but the value stays a dict at run time"
        }
        _ => alternative,
    };
    let (line, column) = owner.parsed.text.position(usize::from(field.start()));
    Some(StructureFinding {
        message,
        path: owner.file.path.clone(),
        source_module: Some(owner.file.module.clone()),
        position: Some((line, column + 1)),
        expected,
        hint: format!("Review ownership and serialization. Consider {advice}."),
        ..StructureFinding::default()
    })
}
