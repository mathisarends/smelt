//! Direct dependency permissions. Transitive consumers never need a grant.
use super::{
    GraphContext, ImportFinding, import_violation, imported_names, join, policy_prefix, skip_import,
};
use crate::checker::analysis::access::withheld;
use crate::checker::config::architecture::ReservedLibrary;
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
                    || is_within(&detail.importer, contract.package)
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
