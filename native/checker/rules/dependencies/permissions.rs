//! Direct dependency permissions. Transitive consumers never need a grant.
use super::{GraphContext, ImportFinding, import_violation, skip_import};
use crate::checker::patterns::is_within;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::json;

pub fn check_importers(rule: &CatalogRule, context: &GraphContext<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for policy in &context.request.architecture.importers {
        let dependency = &policy.dependency;
        let key = format!("architecture.importers.{dependency}");
        let source = context.request.policy_source(&format!("{key}.only"));
        for detail in context.imports.all_imports() {
            if skip_import(context, detail)
                || !detail.names.iter().any(|name| is_within(name, dependency))
                || policy
                    .only
                    .iter()
                    .any(|name| selects(name, &detail.importer))
            {
                continue;
            }
            let allowed = super::join(&policy.only);
            let reason = policy.reason.as_deref().unwrap_or_default();
            found.push(import_violation(rule, context, detail, ImportFinding {
                message: format!("{} must not import {dependency} directly", detail.importer),
                expected: json!({"dependency":dependency,"only":policy.only,"reason":policy.reason,"source":source,"key":key}),
                hint: Some(format!("Direct importers allowed by {source} ({key}): {allowed}. {reason}").trim_end().to_owned()),
                chain: Vec::new(), edge:None,
            }));
        }
    }
    found
}

fn selects(selector: &str, module: &str) -> bool {
    match selector.strip_suffix(".**") {
        Some(prefix) => is_within(module, prefix),
        None => selector == module,
    }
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
