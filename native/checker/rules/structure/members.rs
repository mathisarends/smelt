//! Public members whose observed use stays inside their module, class or tests, and
//! definitions nothing uses.
use super::declared_public;
use super::module_symbols::module_symbols;
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::architecture::ModuleKind;
use crate::checker::analysis::members::{AttributeMember, Member, MemberKind, MemberUsageIndex};
use serde_json::json;
use std::collections::HashSet;

/// A private spelling of `name` that `occupied` does not bind yet.
pub(super) fn private_name(name: &str, occupied: &HashSet<String>) -> String {
    let preferred = format!("_{}", name.trim_start_matches('_'));
    if !occupied.contains(&preferred) {
        return preferred;
    }
    let mut candidate = format!("{preferred}_internal");
    let mut suffix = 2;
    while occupied.contains(&candidate) {
        candidate = format!("{preferred}_internal_{suffix}");
        suffix += 1;
    }
    candidate
}

/// Repair wording that names the target only when a collision changes it.
pub(super) fn rename_advice(name: &str, suggested: &str) -> String {
    if suggested == format!("_{}", name.trim_start_matches('_')) {
        return "add a leading underscore".to_owned();
    }
    format!("rename to {suggested} (the underscored name is taken)")
}

pub(super) fn is_composition_root(context: &StructureContext<'_>, module: &str) -> bool {
    context
        .model
        .info(module)
        .is_some_and(|info| info.kind == ModuleKind::CompositionRoot)
}

/// How a name that only tests use stays public.
const OUTSIDE_CALLERS: &str =
    "List a name that callers outside the analyzed code use in project.public_api.";

fn qualified(member: &Member<'_>) -> String {
    match &member.owner {
        Some(owner) => format!("{}.{}", owner.name, member.node.name),
        None => member.node.name.clone(),
    }
}

/// visibility/prefer-private-symbol: a public function or method used only inside its module or class.
///
/// complexity/unused-definition reports those nothing uses.
pub fn check_internal_members(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let usage = context.member_usage();
    let scope = MemberUsageIndex::usage_scope(context.project);
    let mut found = Vec::new();
    for member in usage.members() {
        let module = member.source.module.as_str();
        if is_composition_root(context, module) {
            continue;
        }
        let node = &member.node;
        if node.name.starts_with('_')
            || member.kind == MemberKind::StaticMethod
            || member.external_use
            || member.unused()
            || (member.owner.is_none() && usage.is_program(module))
        {
            continue;
        }
        let qualified = qualified(member);
        let suggested = private_name(&node.name, &member.occupied_names);
        let place = if member.owner.is_some() {
            "class"
        } else {
            "module"
        };
        found.push(StructureFinding {
            message: format!("{qualified} is public, but has no observed use outside its {place}"),
            path: member.source.path.clone(),
            position: Some((node.line, node.column)),
            source_module: Some(module.to_owned()),
            target_module: Some(format!("{module}.{qualified}")),
            expected: json!({
                "kind": member.kind.as_str(),
                "class": member.owner.as_ref().map(|owner| owner.name.clone()),
                "member": node.name,
                "suggested_name": suggested,
                "usage_scope": scope,
                "observed_usage": "internal-only",
                "internal_references": member.internal_references,
                "automatic_rename": false,
            }),
            hint: format!(
                "Unless public by design, {}. Otherwise export it, list it in project.public_api when callers outside the analyzed code use it, or add `# smelt: ignore[visibility/prefer-private-symbol] -- <reason>` on the definition.",
                rename_advice(&node.name, &suggested)
            ),
            ..StructureFinding::default()
        });
    }
    found
}

/// complexity/unused-definition: a function, method, class, constant or alias nothing uses.
///
/// An unused class is one finding; its methods are not reported on their own, unless
/// `project.public_api` keeps the class: then its private methods stay checked.
pub fn check_unused_definitions(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let usage = context.member_usage();
    let scope = MemberUsageIndex::usage_scope(context.project);
    let public_api = context.contracts.declared_public();
    let mut found = Vec::new();
    for class in usage.unused_classes() {
        let module = class.source.module.as_str();
        if is_composition_root(context, module) {
            continue;
        }
        let name = &class.node.name;
        found.push(unused_finding(
            UnusedDefinition {
                kind: "class",
                class: None,
                name,
                module,
                path: &class.source.path,
                position: (class.node.line, class.node.column),
            },
            &scope,
        ));
    }
    for member in usage.members() {
        let module = member.source.module.as_str();
        let name = &member.node.name;
        if is_composition_root(context, module)
            || !member.unused()
            || member.hidden_use
            || is_special(name)
            || (usage.in_unused_class(member)
                && !declared_public::keeps_members_of(&public_api, member))
        {
            continue;
        }
        found.push(unused_finding(
            UnusedDefinition {
                kind: member.kind.as_str(),
                class: member.owner.as_ref().map(|owner| owner.name.as_str()),
                name,
                module,
                path: &member.source.path,
                position: (member.node.line, member.node.column),
            },
            &scope,
        ));
    }
    for symbol in module_symbols(context) {
        if !symbol.references.is_empty() {
            continue;
        }
        found.push(unused_finding(
            UnusedDefinition {
                kind: symbol.kind,
                class: None,
                name: symbol.name,
                module: &symbol.source.module,
                path: &symbol.source.path,
                position: (symbol.line, symbol.column),
            },
            &scope,
        ));
    }
    found
}

struct UnusedDefinition<'d> {
    kind: &'d str,
    class: Option<&'d str>,
    name: &'d str,
    module: &'d str,
    path: &'d str,
    position: (usize, usize),
}

fn unused_finding(definition: UnusedDefinition<'_>, scope: &serde_json::Value) -> StructureFinding {
    let UnusedDefinition {
        kind,
        class,
        name,
        module,
        path,
        position,
    } = definition;
    let qualified = class.map_or_else(|| name.to_owned(), |class| format!("{class}.{name}"));
    let label = kind.replace('-', " ");
    StructureFinding {
        message: format!("{label} {qualified} has no observed use"),
        path: path.to_owned(),
        position: Some(position),
        source_module: Some(module.to_owned()),
        target_module: Some(format!("{module}.{qualified}")),
        expected: json!({
            "kind": kind,
            "definition": qualified,
            "class": class,
            "name": name,
            "visibility": if name.starts_with('_') { "private" } else { "public" },
            "usage_scope": scope,
            "automatic_removal": false,
        }),
        hint: "Delete it unless something Smelt cannot see uses it. List the API of an outside consumer in project.public_api; keep what a framework, a plugin host or reflection uses with `# smelt: ignore[complexity/unused-definition] -- <who uses it>` on the definition.".to_owned(),
        ..StructureFinding::default()
    }
}

fn is_special(name: &str) -> bool {
    name.len() > 4 && name.starts_with("__") && name.ends_with("__")
}

/// layout/misplaced-static-helper: an internal static method that could be a private module function.
pub fn check_static_helpers(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let usage = context.member_usage();
    let scope = MemberUsageIndex::usage_scope(context.project);
    let mut found = Vec::new();
    for member in usage.members() {
        if member.kind != MemberKind::StaticMethod
            || member.external_use
            || member.class_dependencies
            || member.node.name.starts_with("__")
            || member.unused()
        {
            continue;
        }
        let node = &member.node;
        let module = member.source.module.as_str();
        let owner = member
            .owner
            .as_ref()
            .map_or("", |owner| owner.name.as_str());
        let name = private_name(&node.name, &member.module_names);
        found.push(StructureFinding {
            message: format!(
                "{owner}.{} is an internal static helper; prefer a private module function",
                node.name
            ),
            path: member.source.path.clone(),
            position: Some((node.line, node.column)),
            source_module: Some(module.to_owned()),
            target_module: Some(format!("{module}.{owner}.{}", node.name)),
            expected: json!({
                "class": member.owner.as_ref().map(|owner| owner.name.clone()),
                "method": node.name,
                "suggested_name": name,
                "usage_scope": scope,
                "destination": module,
                "internal_references": member.internal_references,
                "automatic_extraction": false,
            }),
            hint: format!(
                "Review moving this helper to {name} at module scope, preserving defaults, annotations and deliberate public APIs."
            ),
            ..StructureFinding::default()
        });
    }
    found
}

/// The configured attribute boundary. A program has no module boundary, so its
/// attributes keep the class boundary.
fn boundary_for<'c>(context: &'c StructureContext<'_>) -> impl Fn(&str) -> String + 'c {
    let usage = context.member_usage();
    move |module: &str| {
        if usage.is_program(module) {
            return "class".to_owned();
        }
        context
            .contracts
            .policy_for(module, "public_attribute_boundary")
            .and_then(|origin| origin.value.as_str())
            .unwrap_or("class")
            .to_owned()
    }
}

/// visibility/prefer-private-symbol: a public data attribute without access outside its boundary.
pub fn check_internal_attributes(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let usage = context.member_usage();
    let scope = MemberUsageIndex::usage_scope(context.project);
    let boundary_for = boundary_for(context);
    let mut found = Vec::new();
    for attribute in usage.internal_attributes(&boundary_for) {
        let suggested = private_name(&attribute.name, &attribute.occupied_names);
        let boundary = boundary_for(&attribute.source.module);
        let mut repair = rename_advice(&attribute.name, &suggested);
        if boundary == "module" {
            repair += " and update same-module reads and writes";
        }
        found.push(StructureFinding {
            message: format!(
                "{} is public, but has no observed access outside its {boundary}",
                attribute_name(attribute)
            ),
            expected: json!({
                "class": attribute.owner.name,
                "attribute": attribute.name,
                "kind": attribute.kind,
                "suggested_name": suggested,
                "boundary": boundary,
                "usage_scope": scope,
                "internal_references": attribute.internal_references,
                "automatic_rename": false,
            }),
            hint: format!(
                "Unless public by design, {repair}. Preserve deliberate public contracts with a project.public_api entry or a reasoned visibility/prefer-private-symbol suppression on the declaration."
            ),
            ..attribute_finding(attribute)
        });
    }
    found
}

fn attribute_name(attribute: &AttributeMember<'_>) -> String {
    format!("{}.{}", attribute.owner.name, attribute.name)
}

fn attribute_finding(attribute: &AttributeMember<'_>) -> StructureFinding {
    let module = &attribute.source.module;
    StructureFinding {
        path: attribute.source.path.clone(),
        position: Some((attribute.node.line, attribute.node.column)),
        source_module: Some(module.clone()),
        target_module: Some(format!("{module}.{}", attribute_name(attribute))),
        ..StructureFinding::default()
    }
}

fn test_references(references: &[(String, usize)]) -> serde_json::Value {
    references
        .iter()
        .map(|(path, line)| json!({"path": path, "line": line}))
        .collect()
}

/// visibility/prefer-private-symbol: a public function only tests use outside its module.
pub fn check_test_only_functions(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let usage = context.member_usage();
    let scope = MemberUsageIndex::usage_scope(context.project);
    let mut found = Vec::new();
    for (function, references) in usage.test_only_functions(context.test_modules) {
        let node = &function.node;
        let module = &function.source.module;
        let suggested = private_name(&node.name, &function.occupied_names);
        let internal = !function.internal_references.is_empty();
        if internal && usage.is_program(module) {
            continue;
        }
        let observed = if internal {
            "among analyzed modules, only tests access it outside its defining module"
        } else {
            "unused outside tests among analyzed modules"
        };
        let advice = rename_advice(&node.name, &suggested);
        found.push(StructureFinding {
            message: format!("{module}.{} is public; {observed}", node.name),
            path: function.source.path.clone(),
            position: Some((node.line, 0)),
            column_less: true,
            source_module: Some(module.clone()),
            expected: json!({
                "function": node.name,
                "suggested_name": suggested,
                "usage_scope": scope,
                "observed_usage": if internal { "internal-and-tests" } else { "tests-only" },
                "internal_references": function.internal_references,
                "test_references": test_references(&references),
            }),
            hint: if internal {
                format!(
                    "Unless public by design, {advice} and test its public caller instead. {OUTSIDE_CALLERS}"
                )
            } else {
                format!("Unless public by design, remove it or {advice}. {OUTSIDE_CALLERS}")
            },
            ..StructureFinding::default()
        });
    }
    found
}

/// visibility/prefer-private-symbol: a public attribute only tests read outside its boundary.
pub fn check_test_only_attributes(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let usage = context.member_usage();
    let scope = MemberUsageIndex::usage_scope(context.project);
    let boundary_for = boundary_for(context);
    let mut found = Vec::new();
    for (attribute, references) in usage.test_only_attributes(context.test_modules, &boundary_for) {
        let suggested = private_name(&attribute.name, &attribute.occupied_names);
        let boundary = boundary_for(&attribute.source.module);
        found.push(StructureFinding {
            message: format!(
                "{} is public; among analyzed modules, only tests read it outside its defining {boundary}",
                attribute_name(attribute)
            ),
            expected: json!({
                "class": attribute.owner.name,
                "attribute": attribute.name,
                "kind": attribute.kind,
                "suggested_name": suggested,
                "boundary": boundary,
                "usage_scope": scope,
                "internal_references": attribute.internal_references,
                "test_references": test_references(&references),
                "automatic_rename": false,
            }),
            hint: format!(
                "Unless public by design, {} and test public behavior instead. {OUTSIDE_CALLERS}",
                rename_advice(&attribute.name, &suggested)
            ),
            ..attribute_finding(attribute)
        });
    }
    found
}
