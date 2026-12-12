//! Definite startup imports of explicitly mapped optional extras.
use super::{GraphContext, ImportFinding, import_violation};
use crate::checker::patterns::is_within;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::{ImportLink, Violation};
use serde_json::json;
use std::collections::HashSet;

pub fn check(rule: &CatalogRule, context: &GraphContext<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for policy in &context.request.architecture.optional_imports {
        let extra = &policy.extra;
        let key = format!("architecture.optional_imports.{extra}");
        let source = context.request.policy_source(&format!("{key}.imports"));
        for entry in &policy.entries {
            let mut reported = HashSet::new();
            for path in context.imports.eager_chains_from(entry) {
                let Some(target) = path.last().filter(|edge| edge.external) else {
                    continue;
                };
                for dependency in &policy.imports {
                    if !target.names.iter().any(|name| is_within(name, dependency))
                        || !reported.insert(dependency)
                    {
                        continue;
                    }
                    let chain = path
                        .iter()
                        .map(|edge| ImportLink {
                            importer: edge.importer.clone(),
                            imported: edge.imported.clone(),
                            line: Some(edge.line),
                        })
                        .collect();
                    let finding = ImportFinding {
                        message: format!(
                            "{entry} eagerly loads {dependency} from optional extra {extra}"
                        ),
                        expected: json!({
                            "entry": entry, "extra": extra, "dependency": dependency,
                            "source": source, "key": key,
                        }),
                        hint: Some(format!(
                            "Defer {dependency} until the optional operation runs. Test {entry} in an installation without {extra}."
                        )),
                        chain,
                        edge: Some(format!("{entry} -> {dependency}")),
                    };
                    found.push(import_violation(rule, context, path[0], finding));
                }
            }
        }
    }
    found
}
