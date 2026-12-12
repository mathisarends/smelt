//! api/foreign-reexport: package initializers that re-export names from outside their package.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::architecture::ModuleKind;
use crate::checker::analysis::bindings::{BindingCounts, Coverage};
use crate::checker::analysis::namespace::resolve_relative;
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::patterns::is_within;
use crate::checker::rules::exports::static_export_declarations;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Alias, Stmt, StmtImportFrom};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashSet;

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    context
        .sources
        .iter()
        .filter(|(source, _)| source.is_package && !is_wiring(context, &source.module))
        .flat_map(|(source, parsed)| check_initializer(source, parsed, context.files))
        .collect()
}

/// A composition root or wiring module assembles names it does not own; architecture/composition-root-leak guards it.
fn is_wiring(context: &StructureContext<'_>, module: &str) -> bool {
    context
        .model
        .info(module)
        .is_some_and(|info| info.wiring || info.kind == ModuleKind::CompositionRoot)
}

fn check_initializer(
    source: &SourceFile,
    parsed: &ParsedSource,
    files: &FileIndex,
) -> Vec<StructureFinding> {
    let tree = parsed.module();
    let Some((exports, declarations)) = static_export_declarations(tree) else {
        return Vec::new();
    };
    let counts = BindingCounts::new(tree, Coverage::Full);
    if counts.get("*") != 0 || counts.get("__all__") != declarations {
        return Vec::new();
    }
    let mut found = Vec::new();
    for statement in &tree.body {
        let Stmt::ImportFrom(node) = statement else {
            continue;
        };
        let Some(base) = foreign_base(node, &source.module, files) else {
            continue;
        };
        let bindings: Vec<_> = node
            .names
            .iter()
            .filter(|alias| is_reexport(alias, &exports) && counts.get(local_name(alias)) == 1)
            .collect();
        if bindings.is_empty() {
            continue;
        }
        let owner = owning_module(&base, &bindings, files);
        let names: Vec<_> = bindings.iter().map(|alias| alias.name.as_str()).collect();
        let edges: Vec<_> = bindings
            .iter()
            .map(|alias| format!("{base}.{} as {}", alias.name, local_name(alias)))
            .collect();
        let (line, column) = parsed.text.position(usize::from(node.start()));
        let (end_line, end_column) = parsed.text.position(usize::from(node.end()));
        let package = &source.module;
        found.push(StructureFinding {
            message: format!("{package} re-exports names it does not own"),
            path: source.path.clone(),
            position: Some((line, column + 1)),
            end_line: Some(end_line),
            end_column: Some(end_column + 1),
            source_module: Some(package.clone()),
            target_module: Some(owner.to_owned()),
            expected: json!({
                "package": package,
                "owner": owner,
                "names": names,
                "reexport_edges": edges,
            }),
            hint: format!(
                "Import {} from {owner} where it is used, or export it from a package \
                 that contains {owner}. Preserve supported import paths and check for \
                 import cycles.",
                names.join(", "),
            ),
            ..StructureFinding::default()
        });
    }
    found
}

/// The project module an import reads from, when it lies outside `package`.
fn foreign_base(node: &StmtImportFrom, package: &str, files: &FileIndex) -> Option<String> {
    if usize::try_from(node.level).ok()? > package.split('.').count() {
        return None;
    }
    let written = node.module.as_ref().map(|module| module.as_str());
    let base = resolve_relative(package, true, node.level, written);
    let foreign = !base.is_empty() && !is_within(&base, package);
    (foreign && files.sources.contains_key(&base)).then_some(base)
}

/// The module that defines the names: a submodule for `from .. import module`.
fn owning_module<'a>(base: &'a str, bindings: &[&Alias], files: &'a FileIndex) -> &'a str {
    let [alias] = bindings else {
        return base;
    };
    files
        .sources
        .get_key_value(&format!("{base}.{}", alias.name))
        .map_or(base, |(module, _)| module.as_str())
}

/// A static `__all__` names the export, or a same-name alias marks it.
fn is_reexport(alias: &Alias, exports: &HashSet<&str>) -> bool {
    let local = local_name(alias);
    if local.starts_with('_') {
        return false;
    }
    exports.contains(local)
        || alias
            .asname
            .as_ref()
            .is_some_and(|name| name.as_str() == alias.name.as_str())
}

fn local_name(alias: &Alias) -> &str {
    alias.asname.as_ref().unwrap_or(&alias.name).as_str()
}
