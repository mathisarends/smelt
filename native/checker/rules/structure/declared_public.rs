//! Names the configuration declares public: `project.public_api` and the
//! `public_symbols` of a package contract.
//!
//! Consumers outside the analyzed code, such as tests in another repository, leave
//! no evidence of their use. The declaration is that evidence for
//! visibility/prefer-private-symbol and complexity/unused-definition; every other
//! rule keeps checking the symbol.
use super::StructureFinding;
use crate::checker::analysis::members::Member;
use crate::checker::analysis::namespace::project_namespaces;
use crate::checker::config::Request;
use crate::checker::contracts::{Contracts, DeclaredPublic};
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::source::ParsedSource;
use serde_json::{Value, json};

/// The findings whose symbol the configuration does not declare public.
pub fn undeclared(
    findings: Vec<StructureFinding>,
    contracts: &Contracts<'_>,
) -> Vec<StructureFinding> {
    let declared = contracts.declared_public();
    if declared.is_empty() {
        return findings;
    }
    findings
        .into_iter()
        .filter(|finding| {
            let Some(name) = symbol(finding) else {
                return true;
            };
            let module = finding.source_module.as_deref().unwrap_or_default();
            !declared.iter().any(|entry| keeps(entry, module, &name))
        })
        .collect()
}

/// Whether `entry` declares `name`, which `module` defines, public.
///
/// A `project.public_api` entry also keeps the names below it: a module keeps what
/// it defines, a class its members. A private name on the way down stays checked,
/// and so does a submodule of a listed package.
fn keeps(entry: &DeclaredPublic, module: &str, name: &str) -> bool {
    let declared = entry.qualified.as_str();
    if declared == name {
        return true;
    }
    let inside_module = declared
        .strip_prefix(module)
        .is_some_and(|rest| rest.is_empty() || rest.starts_with('.'));
    entry.with_members
        && inside_module
        && name
            .strip_prefix(declared)
            .and_then(|rest| rest.strip_prefix('.'))
            .is_some_and(|below| !below.split('.').any(|part| part.starts_with('_')))
}

/// Whether a `project.public_api` entry keeps the class that owns `member`.
pub fn keeps_members_of(declared: &[DeclaredPublic], member: &Member<'_>) -> bool {
    let Some(owner) = &member.owner else {
        return false;
    };
    let module = member.source.module.as_str();
    let class = format!("{module}.{}", owner.name);
    declared
        .iter()
        .any(|entry| entry.with_members && keeps(entry, module, &class))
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
                .find(|end| namespaces.contains_key(parts[..*end].join(".").as_str()));
            let problem = match module_end {
                None if entry.with_members => {
                    format!("{} matches no analyzed module", entry.qualified)
                }
                None => return None,
                Some(end) if end == parts.len() => {
                    if entry.with_members {
                        return None;
                    }
                    format!("{} names a module, not a symbol", entry.qualified)
                }
                Some(end) => {
                    let module = parts[..end].join(".");
                    let namespace = &namespaces[module.as_str()];
                    let name = parts[end];
                    if namespace.defined.contains(name) || namespace.imported.contains_key(name) {
                        return None;
                    }
                    if entry.with_members {
                        format!(
                            "{} matches no module and no name that {module} defines",
                            entry.qualified
                        )
                    } else {
                        format!("{} matches no name that {module} defines", entry.qualified)
                    }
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
