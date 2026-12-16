//! Declared test seams that no test uses.
//!
//! A seam outlives its tests silently: the private module stays importable for
//! every matching test although none needs it any more.
use crate::checker::analysis::imports::ImportIndex;
use crate::checker::config::Request;
use crate::checker::contracts::Contracts;
use crate::checker::patterns::ModulePattern;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

/// A configuration warning for each seam that no import of a matching test reaches.
pub fn unused_seams(
    request: &Request,
    contracts: &Contracts<'_>,
    imports: &ImportIndex,
) -> Vec<Value> {
    // A wildcard contract states one seam for several packages; any of them uses it.
    let mut used: BTreeMap<&str, bool> = BTreeMap::new();
    for contract in &contracts.resolved {
        for seam in &contract.spec.test_seams {
            let patterns: Vec<ModulePattern> = seam
                .modules
                .iter()
                .filter_map(|entry| ModulePattern::new(&contract.qualify(entry)).ok())
                .collect();
            let reached = imports.imports_in_tests().iter().any(|(path, detail)| {
                seam.tests.iter().any(|glob| glob.matches(path))
                    && targets(&detail.imported, &detail.names)
                        .iter()
                        .any(|module| patterns.iter().any(|pattern| pattern.matches(module)))
            });
            *used.entry(seam.key.as_str()).or_default() |= reached;
        }
    }
    used.into_iter()
        .filter(|(_, reached)| !reached)
        .map(|(key, _)| {
            json!({
                "key": key,
                "source": request.policy_source(key),
                "message": "no test that this seam names imports one of its modules; remove the seam or correct its modules and tests",
            })
        })
        .collect()
}

/// The module an import names and the submodules its `from` names may bind.
fn targets<'a>(imported: &'a str, names: &'a [String]) -> BTreeSet<&'a str> {
    std::iter::once(imported)
        .chain(names.iter().map(String::as_str))
        .collect()
}
