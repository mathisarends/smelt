//! Shallow freezing still permits mutation of a collection stored in a model field.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name,
};
use crate::checker::analysis::namespace::{Namespace, resolve_export};
use crate::checker::analysis::nodes::assigned_call;
use crate::checker::files::SourceFile;
use crate::checker::rules::frozen_collections::mutable_collection;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::{Expr, ModModule, Stmt, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

/// Only unconditional, uniquely bound imports can carry a freeze through a facade.
fn namespace(file: &SourceFile, module: &ModModule) -> Namespace {
    let counts = BindingCounts::new(module, Coverage::Full);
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

fn parent(
    class: &StmtClassDef,
    module: &str,
    namespaces: &HashMap<&str, Namespace>,
) -> Option<String> {
    let [base] = class.bases() else { return None };
    let names = namespaces.get(module)?;
    if !names.defined.contains(class.name.as_str())
        || !class.keywords().is_empty()
        || !class.decorator_list.is_empty()
    {
        return None;
    }
    let (owner, name) = match base {
        Expr::Name(name) => resolve_export(module, name.id.as_str(), namespaces)?,
        Expr::Attribute(attr) => {
            let owner = qualified_name(&attr.value, &names.imported)?;
            resolve_export(&owner, attr.attr.as_str(), namespaces)?
        }
        _ => return None,
    };
    Some(format!("{owner}.{}", name?))
}

fn frozen(
    class: &StmtClassDef,
    bindings: &HashMap<String, String>,
    inherited: bool,
) -> Option<bool> {
    let counts = BindingCounts::direct_of_statements(&class.body);
    // A legacy inner Config can override the inherited model configuration.
    if counts.get("Config") != 0 {
        return None;
    }
    match counts.get("model_config") {
        0 => return Some(inherited),
        1 => (),
        _ => return None,
    }
    let (_, call) = class
        .body
        .iter()
        .filter_map(assigned_call)
        .find(|(name, _)| *name == "model_config")?;
    if !matches!(
        qualified_name(&call.func, bindings).as_deref(),
        Some("pydantic.ConfigDict" | "pydantic.config.ConfigDict")
    ) || !call.arguments.args.is_empty()
    {
        return None;
    }
    let mut result = inherited;
    for kw in &call.arguments.keywords {
        if kw.arg.as_ref()?.as_str() == "frozen" {
            let Expr::BooleanLiteral(value) = &kw.value else {
                return None;
            };
            result = value.value;
        }
    }
    Some(result)
}

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let mut namespaces: HashMap<_, _> = context
        .sources
        .par_iter()
        .map(|(file, parsed)| (file.module.as_str(), namespace(file, parsed.module())))
        .collect();
    let mut pending = Vec::new();
    for library in ["pydantic", "pydantic.main"] {
        if namespaces.contains_key(library) {
            continue;
        }
        namespaces.insert(
            library,
            Namespace {
                imported: HashMap::new(),
                defined: HashSet::from(["BaseModel".to_owned()]),
            },
        );
        pending.push((format!("{library}.BaseModel"), false));
    }
    let mut children: HashMap<String, Vec<_>> = HashMap::new();
    for &(file, parsed) in context.sources {
        for class in parsed
            .module()
            .body
            .iter()
            .filter_map(Stmt::as_class_def_stmt)
        {
            if let Some(base) = parent(class, &file.module, &namespaces) {
                children
                    .entry(base)
                    .or_default()
                    .push((file, parsed, class));
            }
        }
    }
    // Walk from BaseModel, so unknown bases and cycles never establish a state.
    // A mutable model can itself have a frozen subclass.
    let mut found = Vec::new();
    while let Some((base, inherited)) = pending.pop() {
        let Some(subclasses) = children.remove(&base) else {
            continue;
        };
        for (file, parsed, class) in subclasses {
            let bindings = &namespaces[file.module.as_str()].imported;
            let Some(state) = frozen(class, bindings, inherited) else {
                continue;
            };
            pending.push((format!("{}.{}", file.module, class.name), state));
            if state {
                found.extend(fields(file, parsed, class, bindings));
            }
        }
    }
    found
}

fn fields(
    file: &SourceFile,
    parsed: &ParsedSource,
    class: &StmtClassDef,
    bindings: &HashMap<String, String>,
) -> impl Iterator<Item = StructureFinding> {
    class.body.iter().filter_map(move |item| {
        let Stmt::AnnAssign(field) = item else {
            return None;
        };
        let name = field.target.as_name_expr()?.id.as_str();
        if name.starts_with('_') || name == "model_config" {
            return None;
        }
        let (kind, alternative) = mutable_collection(&field.annotation, bindings, true)?;
        let advice = match kind.as_str() {
            // Validation already copies the input, so the copy a dataclass needs is not
            // worth the serializer that a MappingProxyType requires here.
            "builtins.dict" => {
                "Mapping[K, V]: Pydantic copies the input and a type checker rejects \
                 writes, but the value stays a dict at run time"
            }
            _ => alternative,
        };
        let (line, column) = parsed.text.position(usize::from(field.start()));
        Some(StructureFinding {
            message: format!(
                "Frozen model {}.{name} contains mutable {} contents",
                class.name,
                kind.trim_start_matches("builtins.")
            ),
            path: file.path.clone(),
            source_module: Some(file.module.clone()),
            position: Some((line, column + 1)),
            expected: json!({
                "class": class.name.as_str(),
                "field": name,
                "mutable_type": kind,
            }),
            hint: format!("Review ownership and serialization. Consider {advice}."),
            ..StructureFinding::default()
        })
    })
}
