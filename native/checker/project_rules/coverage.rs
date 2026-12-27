//! Check the reach of a declaration independently of the facts it forbids or requires.
use super::plan::{Plan, Query};
use crate::checker::analysis::architecture::ArchitectureModel;
use crate::checker::patterns::is_within;
use crate::checker::rule_policy::PolicyInputs;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::json;

pub(in crate::checker) fn scope_findings(
    inputs: &PolicyInputs<'_>,
    model: &ArchitectureModel<'_>,
    meta: &[&CatalogRule],
) -> Vec<Violation> {
    let active = |code: &str| meta.iter().copied().find(|rule| rule.code == code);
    let unknown = active("meta/unknown-project-rule-package");
    let unused = active("meta/unused-project-rule-exclusion");
    let empty = active("meta/empty-project-rule-scope");
    let mut found = Vec::new();
    if unknown.is_none() && unused.is_none() && empty.is_none() {
        return found;
    }

    for plan in &inputs.request.plans {
        if !inputs.configured.contains(plan.code.as_str()) {
            continue;
        }
        let scope = &plan.scope;
        if let Some(package) = &scope.package
            && !inputs.files.sources.contains_key(package)
            && inputs.files.package_path(package).is_none()
        {
            if let Some(rule) = unknown {
                found.push(finding(
                    rule,
                    plan,
                    Some(package),
                    format!(
                        "{} names unknown production package or module '{package}'",
                        plan.code
                    ),
                    "Update in_package to the current dotted name or retire the obsolete rule.",
                ));
            }
            // A missing root explains both the empty scope and any unused exclusions.
            continue;
        }
        if empty.is_none() && (unused.is_none() || scope.excluded.is_empty()) {
            continue;
        }
        let Some(target) = inputs.catalog.iter().find(|rule| rule.code == plan.code) else {
            continue;
        };
        let mut reached = false;
        let mut used = vec![false; scope.excluded.len()];
        for source in inputs.files.sources.values() {
            if matches!(plan.query, Query::PackageFiles(_)) && !source.is_package {
                continue;
            }
            let info = scope
                .layer
                .as_ref()
                .and_then(|_| model.info(&source.module));
            let layer = info.as_ref().and_then(|info| info.layer.as_deref());
            if !scope.includes(&source.module, layer, &inputs.request.workspace_packages)
                || !inputs.settings.enabled(
                    target,
                    inputs.contracts,
                    &source.module,
                    &source.path,
                    false,
                )
            {
                continue;
            }
            // A parent exclusion already removes its entire subtree in either order.
            let exclusion = scope
                .excluded
                .iter()
                .enumerate()
                .filter(|(_, package)| is_within(&source.module, package))
                .min_by_key(|(_, package)| package.len());
            if let Some((index, _)) = exclusion {
                used[index] = true;
            } else {
                reached = true;
                if unused.is_none() || scope.excluded.is_empty() {
                    break;
                }
            }
        }
        if !reached && let Some(rule) = empty {
            let subject = scope.describe(plan.code.clone());
            found.push(finding(
                rule, plan, None, format!("{subject} reaches no production source"),
                "Review the combined scopes, exclusions and local rule settings or retire the rule.",
            ));
        }
        if let Some(rule) = unused {
            for (package, used) in scope.excluded.iter().zip(used) {
                if !used {
                    found.push(finding(
                        rule,
                        plan,
                        Some(package),
                        format!(
                            "{} excludes '{package}' but this removes no additional source",
                            plan.code
                        ),
                        "Remove the redundant exclusion or point it at the intended subtree.",
                    ));
                }
            }
        }
    }
    found
}

fn finding(
    rule: &CatalogRule,
    plan: &Plan,
    package: Option<&str>,
    message: String,
    hint: &str,
) -> Violation {
    let mut expected = json!({"project_rule": plan.code});
    if let Some(package) = package {
        expected["package"] = json!(package);
    }
    Violation {
        code: rule.code.clone(),
        rule: rule.name.clone(),
        category: rule.category.clone(),
        message,
        path: plan.origin.path.clone(),
        line: Some(plan.origin.line),
        column: Some(plan.origin.column),
        end_line: Some(plan.origin.line),
        end_column: None,
        source_module: None,
        target_module: None,
        import_chain: Vec::new(),
        feature: None,
        layer: None,
        edge: Some(format!("{}:{}", plan.code, package.unwrap_or_default())),
        expected,
        hint: Some(hint.to_owned()),
        fix: None,
    }
}
