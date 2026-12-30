//! Direct dependency permissions. Transitive consumers never need a grant.
use super::{
    GraphContext, ImportFinding, boundaries, import_violation, imported_names, join, policy_prefix,
    skip_import,
};
use crate::checker::analysis::architecture::ArchitectureModel;
use crate::checker::config::architecture::ReservedLibrary;
use crate::checker::contracts::Contracts;
use crate::checker::patterns::{is_within, selects};
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::json;

/// Direct imports of a library that `third_party` lists only for other modules.
pub fn check_reserved_libraries(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    scope: &str,
) -> Vec<Violation> {
    let model = context.model;
    if model.config.reserved.is_empty() {
        return Vec::new();
    }
    let mut found = Vec::new();
    for detail in context.imports.all_imports() {
        if !model.owns(&detail.importer) || skip_import(context, detail) {
            continue;
        }
        let Some(reserved) = imported_names(detail)
            .into_iter()
            .find_map(|name| withheld(model, &detail.importer, name))
        else {
            continue;
        };
        let ReservedLibrary {
            library, modules, ..
        } = reserved;
        let layers = model.config.layers_listing(library);
        let mut allowed = modules.clone();
        allowed.extend(layers.iter().map(|layer| format!("layer {layer}")));
        let allowed = join(&allowed);
        let key = format!(
            "{}architecture.third_party.{}",
            policy_prefix(scope),
            modules[0]
        );
        let source = context.request.policy_source(&key);
        found.push(import_violation(
            rule,
            context,
            detail,
            ImportFinding {
                message: format!(
                    "{} must not import {library} (only {allowed} may)",
                    detail.importer
                ),
                expected: json!({
                    "library": library, "modules": modules, "layers": layers,
                    "source": source, "key": key,
                }),
                hint: Some(format!(
                    "Use what {allowed} offers instead. If this module should import {library} \
                     itself, list it for the module in architecture.third_party ({source})."
                )),
                chain: Vec::new(),
                edge: None,
            },
        ));
    }
    found
}

/// The reservation that keeps `importer` from importing `name`.
fn withheld<'m>(
    model: &'m ArchitectureModel<'_>,
    importer: &str,
    name: &str,
) -> Option<&'m ReservedLibrary> {
    let reserved = model.config.reservation(name)?;
    let info = model.info(importer);
    let layer = info.as_deref().and_then(|info| info.layer.as_deref());
    (!model.config.permits_library(importer, layer, name)).then_some(reserved)
}

/// Check a known type against direct import restrictions before recommending it.
pub(crate) fn permits_reference(
    model: &ArchitectureModel<'_>,
    contracts: &Contracts<'_>,
    importer: &str,
    qualified: &str,
) -> bool {
    let Some((module, symbol)) = qualified.rsplit_once('.') else {
        return false;
    };
    if withheld(model.part_for(importer), importer, qualified).is_some()
        || !boundaries::permits_dependency(model, importer, module)
    {
        return false;
    }
    for contract in &contracts.resolved {
        if !is_within(module, contract.package) {
            continue;
        }
        if !is_within(importer, contract.package)
            && (!contract.exposes(module) || contract.restriction(importer, module).is_some())
        {
            return false;
        }
        if contract.spec.symbols.iter().any(|rule| {
            selects(&rule.consumer, importer)
                && contract.qualify(&rule.entry) == module
                && !rule.allowed.iter().any(|allowed| allowed == symbol)
        }) {
            return false;
        }
    }
    true
}

/// A named import is checked at the facade, before the caller's local alias.
/// The canonical export resolver excludes module values and opaque re-exports.
pub fn check_symbols(rule: &CatalogRule, context: &GraphContext<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    let usage = context.facade_usage();
    let (canonical, _) = usage.canonical_exports(context.canonical_exports);
    for contract in &context.contracts.resolved {
        for policy in &contract.spec.symbols {
            let entry = contract.qualify(&policy.entry);
            let source = context.request.policy_source(&policy.key);
            for detail in context.imports.all_imports() {
                if detail.from_module.as_deref() != Some(&entry)
                    || skip_import(context, detail)
                    || !selects(&policy.consumer, &detail.importer)
                {
                    continue;
                }
                for name in &detail.names {
                    let Some((module, symbol)) = name.rsplit_once('.') else {
                        continue;
                    };
                    if module != entry
                        || symbol == "*"
                        || policy.allowed.iter().any(|allowed| allowed == symbol)
                    {
                        continue;
                    }
                    let Some(definition) = usage.resolve(module, symbol) else {
                        continue;
                    };
                    let original = format!("{}.{}", definition.module, definition.name);
                    let edge = crate::checker::analysis::imports::ImportDetail {
                        imported: entry.clone(),
                        ..detail.clone()
                    };
                    let importer = &detail.importer;
                    let allowed = super::join(&policy.allowed);
                    let key = &policy.key;
                    let finding = ImportFinding {
                        message: format!("{importer} must not import {symbol} from {entry}"),
                        expected: json!({
                            "entry": entry, "symbol": symbol, "consumer": importer,
                            "selector": policy.consumer, "allowed": policy.allowed,
                            "definition": original, "canonical_export": canonical.get(&original),
                            "source": source, "key": key,
                        }),
                        hint: Some(format!(
                            "Use an allowed export ({allowed}) or review {key} in {source}."
                        )),
                        chain: Vec::new(),
                        edge: Some(format!("{importer} -> {name}")),
                    };
                    found.push(import_violation(rule, context, &edge, finding));
                }
            }
        }
    }
    found
}
