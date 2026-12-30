//! Explain default-deny cross-feature allowances using architecture/cross-feature-import's own edges.
use super::{BoundaryImport, GraphContext, boundaries::feature_pair, skip_import};
use crate::checker::analysis::namespace::resolve_export;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Default)]
struct Edge {
    locations: BTreeSet<(String, usize, usize)>,
    symbols: BTreeSet<String>,
    overlaps: Vec<usize>,
    chain: Vec<String>,
}

pub struct Usage {
    source: String,
    key: String,
    label: String,
    incomplete: bool,
    edges: BTreeMap<(String, String), Edge>,
}

pub(super) fn collect(
    context: &GraphContext<'_>,
    scope: &str,
    imports: &[BoundaryImport<'_>],
) -> Vec<Usage> {
    let model = context.model;
    let cross = &model.config.cross_feature;
    let grants = cross.grants();
    if !cross.deny_by_default || grants.is_empty() {
        return Vec::new();
    }
    let prefix = if scope.is_empty() {
        String::new()
    } else {
        format!("members.{scope}.")
    };
    let incomplete = context.imports.unresolved().any(|item| {
        item["importer"]
            .as_str()
            .is_some_and(|module| model.owns(module))
            && (item["type_checking"] != true || model.config.import_graph.include_type_checking)
    });
    let mut usage: Vec<_> = grants
        .iter()
        .map(|(entry, grant)| {
            let key = format!("{prefix}architecture.cross_feature.{entry}");
            Usage {
                source: context.request.policy_source(&key),
                key,
                label: grant.label(),
                incomplete,
                edges: BTreeMap::new(),
            }
        })
        .collect();
    for item in imports {
        if item.target.external || skip_import(context, item.first) {
            continue;
        }
        let (Some(source), Some(target)) = (
            model.info(&item.first.importer),
            model.info(&item.target.imported),
        ) else {
            continue;
        };
        let Some((from, to)) = feature_pair(&source, &target) else {
            continue;
        };
        let (Some(left), Some(right)) = (source.layer.as_deref(), target.layer.as_deref()) else {
            continue;
        };
        let matches: Vec<_> = grants
            .iter()
            .enumerate()
            .filter_map(|(i, (_, grant))| grant.matches((from, left), (to, right)).then_some(i))
            .collect();
        let detail = item.detail();
        for &index in &matches {
            let key = (detail.importer.clone(), detail.imported.clone());
            let edge = usage[index].edges.entry(key).or_default();
            // An import needs its dependency and its exposed layer; only
            // allowances can stand in for one another.
            edge.overlaps = matches
                .iter()
                .copied()
                .filter(|other| *other != index && !cross.by_feature())
                .collect();
            edge.locations.insert((
                context.files.sources[&detail.importer].path.clone(),
                detail.line,
                detail.column,
            ));
            edge.chain = item.chain.iter().map(|hop| hop.imported.clone()).collect();
            for name in &detail.names {
                if let Some((module, symbol)) = name.rsplit_once('.')
                    && module == detail.imported
                    && matches!(
                        resolve_export(module, symbol, context.namespaces()),
                        Some((_, Some(_)))
                    )
                {
                    edge.symbols.insert(symbol.to_owned());
                }
            }
        }
    }
    usage
}

/// Absence is meaningful only after discovery and the scope check have finished.
pub fn finish(
    usage: Vec<Usage>,
    coverage: &mut Value,
    full: bool,
    rule: Option<&CatalogRule>,
) -> Vec<Violation> {
    let incomplete = if !full {
        Some("partial check")
    } else if coverage["complete"] != true {
        Some("incomplete coverage")
    } else if coverage["counts"]["excluded"] != 0 {
        Some("excluded sources")
    } else if !coverage["omitted_workspace_members"]
        .as_array()
        .is_some_and(Vec::is_empty)
    {
        Some("omitted workspace members")
    } else {
        None
    };
    let mut found = Vec::new();
    let mut report = Vec::new();
    for item in usage {
        let reason = incomplete.or(item.incomplete.then_some("unresolved imports"));
        let status = if reason.is_some() {
            "unassessed"
        } else if item.edges.is_empty() {
            if let Some(rule) = rule {
                found.push(item.unused(rule));
            }
            "unused"
        } else if item.edges.values().all(|edge| !edge.overlaps.is_empty()) {
            "overlapping"
        } else {
            "used"
        };
        let edges: Vec<_> = item
            .edges
            .into_iter()
            .map(|((importer, target), edge)| {
                let locations: Vec<_> = edge
                    .locations
                    .into_iter()
                    .map(|(path, line, column)| {
                        json!({
                            "path": path, "line": line, "column": column,
                        })
                    })
                    .collect();
                json!({
                    "importer": importer, "target": target, "locations": locations,
                    "symbols": edge.symbols, "also_allowed_by": edge.overlaps, "via": edge.chain,
                })
            })
            .collect();
        report.push(json!({
            "source": item.source, "key": item.key, "selector": item.label,
            "status": status, "reason": reason, "edge_count": edges.len(), "edges": edges,
        }));
    }
    coverage["allowance_usage"] = Value::Array(report);
    found
}

impl Usage {
    fn unused(&self, rule: &CatalogRule) -> Violation {
        let hint = "Review this allowance with its owner. Keep documented future access. \
                    Static imports cannot establish every runtime use.";
        Violation {
            code: rule.code.clone(),
            rule: rule.name.clone(),
            category: rule.category.clone(),
            message: format!(
                "{} ({}) has no observed cross-feature imports",
                self.key, self.label
            ),
            path: self.source.clone(),
            line: None,
            column: None,
            end_line: None,
            end_column: None,
            source_module: None,
            target_module: None,
            import_chain: Vec::new(),
            feature: None,
            layer: None,
            edge: Some(self.label.clone()),
            expected: json!({
                "key": self.key, "source": self.source, "selector": self.label, "edge_count": 0,
            }),
            hint: Some(hint.to_owned()),
            fix: None,
        }
    }
}
