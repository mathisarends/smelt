//! Dependency names of importer and optional-import policies that match nothing.
//!
//! A misspelled name switches its policy off without a finding. A policy may also
//! name a dependency nobody imports yet, to keep it out, so a name the project
//! metadata or the environment knows stays silent.
use crate::checker::analysis::imports::{ImportIndex, explicit_import_names};
use crate::checker::analysis::installed::Environment;
use crate::checker::analysis::similarity::close_matches;
use crate::checker::analysis::workspace::{canonicalize_name, declared_distributions};
use crate::checker::config::Request;
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::patterns::is_within;
use crate::checker::source::ParsedSource;
use serde_json::{Value, json};
use std::collections::BTreeSet;

/// One policy name: its key, the key its source is looked up by, and the name.
struct PolicyName<'a> {
    key: String,
    source_key: String,
    dependency: &'a str,
}

/// A configuration diagnostic for each policy name that no analyzed import, first-party
/// module, installed module or declared distribution matches.
///
/// Distribution and import names can differ (`PyYAML` and `yaml`). A declared
/// distribution that is not installed and whose name resembles the policy name
/// could provide it, so that name stays silent too.
pub fn unmatched(
    request: &Request,
    files: &FileIndex,
    imports: &ImportIndex,
    tests: &[(&SourceFile, &ParsedSource)],
    active: impl Fn(&str) -> bool,
) -> Vec<Value> {
    let mut names = Vec::new();
    if active("architecture/forbidden-importer") {
        for policy in &request.architecture.importers {
            let key = format!("architecture.importers.{}", policy.name);
            if policy.dependencies == [policy.name.as_str()] {
                names.push(PolicyName {
                    source_key: format!("{key}.only"),
                    key,
                    dependency: &policy.name,
                });
                continue;
            }
            for (index, dependency) in policy.dependencies.iter().enumerate() {
                names.push(PolicyName {
                    key: format!("{key}.dependencies[{index}]"),
                    source_key: format!("{key}.dependencies"),
                    dependency,
                });
            }
        }
    }
    let local = active("architecture/forbidden-local-import");
    let mut extras = Vec::new();
    if local || active("architecture/eager-optional-import") {
        for policy in &request.architecture.optional_imports {
            let key = format!("architecture.optional_imports.{}.imports", policy.extra);
            for (index, dependency) in policy.imports.iter().enumerate() {
                extras.push(PolicyName {
                    key: format!("{key}[{index}]"),
                    source_key: key.clone(),
                    dependency,
                });
            }
        }
    }
    if names.is_empty() && extras.is_empty() {
        return Vec::new();
    }
    let details: Vec<_> = imports
        .all_imports()
        .chain(imports.imports_in_tests().iter().map(|(_, detail)| detail))
        .collect();
    let imported: BTreeSet<&str> = details
        .iter()
        .flat_map(|detail| {
            detail
                .names
                .iter()
                .map(String::as_str)
                .chain([detail.imported.as_str()])
        })
        .collect();
    let unknown = |name: &PolicyName<'_>| {
        !imported.iter().any(|item| is_within(item, name.dependency))
            && !first_party(files, name.dependency)
    };
    names.retain(unknown);
    extras.retain(unknown);
    // Test edges only name project modules. A deferred SDK import in a
    // test helper still substantiates its extra, even in a minimal install.
    // Keep that evidence separate from production importer restrictions.
    if local {
        for (_, parsed) in tests {
            if extras.is_empty() {
                break;
            }
            for target in explicit_import_names(parsed) {
                extras.retain(|name| !is_within(&target, name.dependency));
            }
        }
    }
    names.extend(extras);
    if names.is_empty() {
        return Vec::new();
    }
    let (Some(environment), Some(declared)) = (
        Environment::read(&files.root),
        declared_distributions(files),
    ) else {
        return Vec::new();
    };
    let missing: Vec<&String> = declared
        .iter()
        .filter(|name| !environment.distributions.contains(*name))
        .collect();
    let candidates: Vec<&str> = details
        .iter()
        .filter(|detail| !detail.leaves_top_level_package())
        .map(|detail| detail.imported.as_str())
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect();
    names
        .into_iter()
        .filter(|name| {
            let top = name.dependency.split('.').next().unwrap_or(name.dependency);
            let wanted = [canonicalize_name(name.dependency), canonicalize_name(top)];
            !environment.modules.contains(top)
                && !wanted.iter().any(|item| declared.contains(item))
                && !missing
                    .iter()
                    .any(|distribution| wanted.iter().any(|item| resembles(distribution, item)))
        })
        .map(|name| {
            let dependency = name.dependency;
            let suggestion = close_matches(dependency, &candidates, 1, 0.75)
                .first()
                .map(|suggestion| format!("; did you mean {suggestion}?"))
                .unwrap_or_default();
            let message = format!(
                "{dependency} matches no analyzed import, installed module or declared dependency{suggestion}"
            );
            json!({
                "key": name.key,
                "source": request.policy_source(&name.source_key),
                "message": message,
            })
        })
        .collect()
}

/// Whether `name` is a discovered module or package, lies inside one, or holds one.
fn first_party(files: &FileIndex, name: &str) -> bool {
    files
        .sources
        .keys()
        .chain(&files.packages)
        .any(|module| is_within(module, name) || is_within(name, module))
}

/// Whether one canonical name contains the other, as `pyyaml` contains `yaml`.
fn resembles(distribution: &str, name: &str) -> bool {
    distribution.contains(name) || name.contains(distribution)
}
