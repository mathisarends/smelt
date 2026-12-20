//! layout/duplicate-module-prefix: sibling modules imported together.
use super::{GraphContext, skip_import};
use crate::checker::rules::structure::{last_segment, module_name_parts};
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};

type Callers<'a> = BTreeMap<&'a str, BTreeSet<&'a str>>;

pub fn check(rule: &CatalogRule, context: &GraphContext<'_>) -> Vec<Violation> {
    let sources = &context.files.sources;
    let mut groups: BTreeMap<(&str, &str), Callers<'_>> = BTreeMap::new();
    for caller in sources.values().filter(|source| !source.is_package) {
        let mut siblings: BTreeMap<(&str, &str), BTreeSet<&str>> = BTreeMap::new();
        for detail in context.imports.imports_of(&caller.module) {
            if detail.external || skip_import(context, detail) {
                continue;
            }
            let module = context.bound_module(detail);
            let Some(source) = sources.get(module) else {
                continue;
            };
            let mut parts = module_name_parts(source);
            let (Some(prefix), Some(_)) = (parts.next(), parts.next()) else {
                continue;
            };
            let parent = module.rsplit_once('.').map_or("", |(parent, _)| parent);
            siblings.entry((parent, prefix)).or_default().insert(module);
        }
        for (key, modules) in siblings {
            if modules.len() >= 2 {
                groups
                    .entry(key)
                    .or_default()
                    .insert(&caller.module, modules);
            }
        }
    }

    let mut found = Vec::new();
    for ((_, prefix), callers) in groups {
        let Some(&first) = callers.values().flatten().min() else {
            continue;
        };
        let info = context.model.info(first);
        let evidence = callers
            .iter()
            .map(|(caller, modules)| {
                let names: Vec<_> = modules.iter().map(|name| last_segment(name)).collect();
                format!("{caller} imports {}", names.join(", "))
            })
            .collect::<Vec<_>>()
            .join(". ");
        found.push(Violation {
            code: rule.code.clone(),
            rule: rule.name.clone(),
            category: rule.category.clone(),
            severity: rule.default_severity.clone(),
            message: format!("sibling modules share the prefix \"{prefix}_\". {evidence}"),
            path: sources[first].path.clone(),
            line: None,
            column: None,
            end_line: None,
            end_column: None,
            source_module: Some(first.to_owned()),
            target_module: None,
            import_chain: Vec::new(),
            feature: info.as_ref().and_then(|info| info.feature.clone()),
            layer: info.as_ref().and_then(|info| info.layer.clone()),
            edge: None,
            expected: json!({
                "prefix": prefix,
                "imports_by_importer": callers,
                "automatic_rename": false,
            }),
            hint: Some(format!(
                "Drop redundant context first. Consider combining related definitions in one \
                 module or grouping separate files in a package named \"{prefix}\". Update imports and exports."
            )),
            fix: None,
        });
    }
    found
}
