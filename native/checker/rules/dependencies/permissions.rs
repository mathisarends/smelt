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
