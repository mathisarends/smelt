//! api/forbidden-module-import private modules of contracted packages and api/excess-package-import-paths package import fan-out.
use super::{GraphContext, ImportFinding, import_violation_at, join_or, skip_import};
use crate::checker::analysis::imports::ImportDetail;
use crate::checker::analysis::namespace::resolve_dotted;
use crate::checker::contracts::{FacadePolicy, ResolvedContract};
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet, VecDeque};

/// api/forbidden-module-import: code outside a contracted package imports one of its private modules.
pub fn check_private_modules(rule: &CatalogRule, context: &GraphContext<'_>) -> Vec<Violation> {
    let contracts: Vec<(&ResolvedContract<'_>, Vec<String>)> = context
        .contracts
        .resolved
        .iter()
        .filter_map(|contract| Some((contract, contract.public()?)))
        .collect();
    if contracts.is_empty() {
        return Vec::new();
    }
    let by_package = contracts_by_package(contracts.iter().map(|(contract, _)| *contract));
    let mut found = Vec::new();
    for (path, detail) in context.package_api_imports() {
        if detail.external || skip_import(context, detail) {
            continue;
        }
        for target in module_targets(context, detail) {
            for index in contracts_holding(&by_package, &target) {
                let (contract, public) = &contracts[index];
                if context.inside_contract(path, &detail.importer, contract)
                    || contract.exposes(&target)
                {
                    continue;
                }
                let detail = ImportDetail {
                    imported: target.clone(),
                    ..detail.clone()
                };
                found.push(import_violation_at(
                    rule,
                    context,
                    &detail,
                    path.to_owned(),
                    ImportFinding {
                        message: format!(
                            "{} imports private module {target} of contract \"{}\"",
                            detail.importer, contract.name
                        ),
                        expected: json!({
                            "contract": contract.name,
                            "package": contract.package,
                            "public": public,
                        }),
                        hint: Some(format!(
                            "Use a public entry point of {}: {}.",
                            contract.package,
                            join_or(public, "none; this package is private")
                        )),
                        chain: Vec::new(),
                        edge: Some(format!(
                            "{} -> {} ({})",
                            detail.importer, contract.package, contract.name
                        )),
                    },
                ));
            }
        }
    }
    found
}

/// The positions of the contracts on each package, so an import meets only
/// the contracts of the packages that hold its target.
fn contracts_by_package<'c>(
    contracts: impl Iterator<Item = &'c ResolvedContract<'c>>,
) -> HashMap<&'c str, Vec<usize>> {
    let mut by_package: HashMap<&str, Vec<usize>> = HashMap::new();
    for (index, contract) in contracts.enumerate() {
        by_package.entry(contract.package).or_default().push(index);
    }
    by_package
}

/// The contracts whose package holds `module`, in contract order.
fn contracts_holding(by_package: &HashMap<&str, Vec<usize>>, module: &str) -> Vec<usize> {
    let mut holding = Vec::new();
    let mut package = module;
    loop {
        holding.extend(by_package.get(package).into_iter().flatten());
        match package.rsplit_once('.') {
            Some((parent, _)) => package = parent,
            None => break,
        }
    }
    holding.sort_unstable();
    holding
}

/// Keep symbol re-exports public, but resolve explicit module-valued aliases.
fn module_targets(context: &GraphContext<'_>, detail: &ImportDetail) -> Vec<String> {
    let imported = context.bound_module(detail).to_owned();
    let mut seen = HashSet::from([imported.clone()]);
    let mut targets = vec![imported];
    for name in &detail.names {
        if let Some((module, None)) = resolve_dotted(name, context.namespaces())
            && seen.insert(module.clone())
        {
            targets.push(module);
        }
    }
    targets
}

/// api/excess-package-import-paths: one caller spreads a package API across several import paths.
pub fn check_bundles(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
) -> Result<Vec<Violation>, String> {
    let mut found = Vec::new();
    let contracts: Vec<(&ResolvedContract<'_>, usize)> = context
        .contracts
        .facade_policies(FacadePolicy::Bundle)
        .map_err(|error| error.render())?
        .into_iter()
        .filter_map(|contract| Some((contract, contract.spec.min_imports_to_bundle?)))
        .collect();
    if contracts.is_empty() {
        return Ok(found);
    }
    let by_package = contracts_by_package(contracts.iter().map(|(contract, _)| *contract));
    // Each caller's targets keep their first import, in import order.
    let mut callers: Vec<BTreeMap<&str, Vec<(&str, &ImportDetail)>>> =
        vec![BTreeMap::new(); contracts.len()];
    for (path, detail) in context.package_api_imports() {
        if detail.external || skip_import(context, detail) {
            continue;
        }
        let imported = context.bound_module(detail);
        for index in contracts_holding(&by_package, imported) {
            let contract = contracts[index].0;
            if context.inside_contract(path, &detail.importer, contract)
                || contract.spec.public.as_ref().is_some_and(|paths| {
                    paths
                        .iter()
                        .any(|entry| contract.qualify(entry) == imported)
                })
            {
                continue;
            }
            let targets = callers[index].entry(path).or_default();
            if !targets.iter().any(|(module, _)| *module == imported) {
                targets.push((imported, detail));
            }
        }
    }
    for (&(contract, threshold), callers) in contracts.iter().zip(callers) {
        for (path, targets) in callers {
            if targets.len() < threshold {
                continue;
            }
            let Some((_, first)) = targets
                .iter()
                .min_by_key(|(_, detail)| (detail.line, detail.column))
            else {
                continue;
            };
            let caller = &first.importer;
            let modules: BTreeSet<&str> = targets.iter().map(|(module, _)| *module).collect();
            let evidence = bundle_evidence(context, path, contract.package, &targets);
            let hint = if evidence.cycle.is_empty() {
                format!(
                    "Review deliberate exports from {}, then combine imports in the same scope \
                     and guard. No cycle was found in the explicit runtime graph; review \
                     initialization before changing exports.",
                    contract.package
                )
            } else {
                format!(
                    "Bundling is blocked by a known runtime import cycle: {}",
                    evidence.cycle.join(" -> ")
                )
            };
            let mut expected = json!({
                "contract": contract.name,
                "package": contract.package,
                "min_imports_to_bundle": threshold,
                "modules": modules,
                "count": targets.len(),
            });
            if let (Value::Object(expected), Value::Object(evidence)) =
                (&mut expected, evidence.to_json())
            {
                expected.extend(evidence);
            }
            found.push(import_violation_at(
                rule,
                context,
                first,
                path.to_owned(),
                ImportFinding {
                    message: format!(
                        "{caller} imports {} modules of {}; consider its package facade",
                        targets.len(),
                        contract.package
                    ),
                    expected,
                    hint: Some(hint),
                    chain: Vec::new(),
                    edge: Some(format!(
                        "{caller} -> {} ({})",
                        contract.package, contract.name
                    )),
                },
            ));
        }
    }
    Ok(found)
}

struct BundleEvidence {
    cycle: Vec<String>,
    exports: Vec<Value>,
}

impl BundleEvidence {
    fn to_json(&self) -> Value {
        let blocked = !self.cycle.is_empty();
        json!({
            "cycle_check": if blocked { "cycle" } else { "no-cycle-found" },
            "cycle": self.cycle,
            "proposed_exports": if blocked { Vec::new() } else { self.exports.clone() },
            "blocked_exports": if blocked { self.exports.clone() } else { Vec::new() },
            "automatic_rewrite": false,
            "initialization_safety": "unproven",
        })
    }
}

fn bundle_evidence(
    context: &GraphContext<'_>,
    path: &str,
    package: &str,
    targets: &[(&str, &ImportDetail)],
) -> BundleEvidence {
    let caller = targets
        .first()
        .map(|(_, detail)| detail.importer.as_str())
        .unwrap_or_default();
    let test = context.is_test_path(path);
    let exports = context
        .facade_usage()
        .gaps(package, true)
        .into_iter()
        .filter(|gap| {
            let importers = if test {
                &gap.test_importers
            } else {
                &gap.source_importers
            };
            importers.iter().any(|importer| importer == caller)
        })
        .map(|gap| {
            let relative = gap
                .module
                .strip_prefix(&format!("{package}."))
                .unwrap_or(&gap.module);
            json!({
                "definition": format!("{}.{}", gap.module, gap.name),
                "name": gap.name,
                "suggested_import": format!("from .{relative} import {}", gap.name),
                "needs_import": gap.needs_import,
            })
        })
        .collect();
    let mut adjacency: HashMap<String, BTreeSet<String>> = context
        .first_party_edges(false)
        .into_iter()
        .map(|(module, children)| {
            (
                module.to_owned(),
                children.into_iter().map(str::to_owned).collect(),
            )
        })
        .collect();
    let graph_caller = match context.files.sources.get(caller) {
        Some(source) if source.path == path => caller.to_owned(),
        _ => format!("<test:{path}>"),
    };
    adjacency
        .entry(graph_caller)
        .or_default()
        .insert(package.to_owned());
    adjacency.entry(package.to_owned()).or_default().extend(
        targets
            .iter()
            .map(|(module, _)| *module)
            .filter(|module| *module != package)
            .map(str::to_owned),
    );
    BundleEvidence {
        cycle: shortest_cycle(package, &adjacency).unwrap_or_default(),
        exports,
    }
}

/// The shortest path `start -> ... -> start`, children in sorted order.
fn shortest_cycle(
    start: &str,
    adjacency: &HashMap<String, BTreeSet<String>>,
) -> Option<Vec<String>> {
    let mut previous: HashMap<&str, &str> = HashMap::new();
    let mut queue: VecDeque<&str> = VecDeque::from([start]);
    let mut visited: HashSet<&str> = HashSet::new();
    while let Some(node) = queue.pop_front() {
        for child in adjacency.get(node).into_iter().flatten() {
            if child == start {
                let mut path = vec![node];
                while let Some(last) = path.last().copied()
                    && last != start
                {
                    path.push(previous[last]);
                }
                let mut cycle: Vec<String> = path.into_iter().rev().map(str::to_owned).collect();
                cycle.push(start.to_owned());
                return Some(cycle);
            }
            if visited.insert(child) {
                previous.insert(child, node);
                queue.push_back(child);
            }
        }
    }
    None
}
