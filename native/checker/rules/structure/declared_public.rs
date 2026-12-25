//! Symbols a package contract declares public through `public_symbols`.
//!
//! Consumers outside the analyzed code, such as tests in another repository, leave
//! no evidence of their use. The declaration is that evidence for
//! visibility/prefer-private-symbol and complexity/unused-definition; every other
//! rule keeps checking the symbol.
use super::StructureFinding;
use crate::checker::analysis::namespace::project_namespaces;
use crate::checker::config::Request;
use crate::checker::contracts::Contracts;
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::source::ParsedSource;
use serde_json::{Value, json};
use std::collections::HashSet;

/// The findings whose symbol no contract declares public.
pub fn undeclared(
    findings: Vec<StructureFinding>,
    contracts: &Contracts<'_>,
) -> Vec<StructureFinding> {
    let declared: HashSet<String> = contracts
        .declared_public()
        .into_iter()
        .map(|entry| entry.qualified)
        .collect();
    if declared.is_empty() {
        return findings;
    }
    findings
        .into_iter()
        .filter(|finding| symbol(finding).is_none_or(|name| !declared.contains(&name)))
        .collect()
}

/// The qualified symbol a visibility/prefer-private-symbol or complexity/unused-definition
/// finding reports.
fn symbol(finding: &StructureFinding) -> Option<String> {
    if let Some(target) = &finding.target_module {
        return Some(target.clone());
    }
    let module = finding.source_module.as_deref()?;
    let name = finding.expected["function"].as_str()?;
    Some(format!("{module}.{name}"))
}

/// A configuration diagnostic for each declared name that no analyzed module defines.
///
/// Only the module and its top-level names are verified: a declared class member
/// stays silent as long as its class exists.
pub fn stale(
    request: &Request,
    contracts: &Contracts<'_>,
    files: &FileIndex,
    sources: &[(&SourceFile, &ParsedSource)],
) -> Vec<Value> {
    let declared = contracts.declared_public();
    if declared.is_empty() {
        return Vec::new();
    }
    let namespaces = project_namespaces(sources, &files.packages);
    declared
        .iter()
        .filter_map(|entry| {
            let parts: Vec<&str> = entry.qualified.split('.').collect();
            let module_end = (1..=parts.len())
                .rev()
                .find(|end| namespaces.contains_key(parts[..*end].join(".").as_str()))?;
            let module = parts[..module_end].join(".");
            let problem = match parts.get(module_end) {
                None => format!("{} names a module, not a symbol", entry.qualified),
                Some(name) => {
                    let namespace = &namespaces[module.as_str()];
                    if namespace.defined.contains(*name) || namespace.imported.contains_key(*name) {
                        return None;
                    }
                    format!("{} matches no name that {module} defines", entry.qualified)
                }
            };
            Some(json!({
                "key": entry.key,
                "source": request.policy_source(&entry.key),
                "message": problem,
            }))
        })
        .collect()
}
