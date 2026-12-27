//! Definite startup imports of explicitly mapped optional extras.
use super::{GraphContext, ImportFinding, import_links, import_violation};
use crate::checker::analysis::imports::ImportIndex;
use crate::checker::config::architecture::OptionalImports;
use crate::checker::patterns::is_within;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::{Value, json};
use std::collections::{BTreeSet, HashSet};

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
                    let finding = ImportFinding {
                        message: format!(
                            "{entry} eagerly loads {dependency} from optional extra {extra}"
                        ),
                        expected: json!({
                            "entry": entry, "extra": extra, "dependency": dependency,
                            "source": source, "key": key,
                        }),
                        hint: Some(format!(
                            "Move the eager re-export or defer {dependency} until the optional operation runs. If Ruff PLC0415 reports the import, see smelt explain architecture/eager-optional-import. Test {entry} without {extra} installed."
                        )),
                        chain: import_links(&path),
                        edge: Some(format!("{entry} -> {dependency}")),
                    };
                    found.push(import_violation(rule, context, path[0], finding));
                }
            }
        }
    }
    found
}

/// The first-party modules each optional-import entry loads at startup, so
/// `smelt context` can name the entries a module must keep loadable.
pub fn startup_loads(policies: &[OptionalImports], imports: &ImportIndex) -> Vec<Value> {
    let mut loads = Vec::new();
    for policy in policies {
        for entry in &policy.entries {
            let modules: BTreeSet<&str> = imports
                .eager_chains_from(entry)
                .into_iter()
                .filter_map(|path| path.last().copied())
                .filter(|edge| !edge.external)
                .map(|edge| edge.imported.as_str())
                .collect();
            loads.push(json!({
                "entry": entry,
                "extra": policy.extra,
                "imports": policy.imports,
                "modules": modules,
            }));
        }
    }
    loads
}
