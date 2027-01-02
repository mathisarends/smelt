//! Check the reach of a declaration independently of the facts it forbids or requires.
use super::plan::{Plan, Query};
use crate::checker::analysis::architecture::ArchitectureModel;
use crate::checker::analysis::edits::is_docstring;
use crate::checker::analysis::nodes::all_classes;
use crate::checker::files::SourceFile;
use crate::checker::patterns::is_within_pattern;
use crate::checker::rule_policy::PolicyInputs;
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::Stmt;
use ruff_python_ast::token::TokenKind;
use serde_json::json;
use std::cmp::Reverse;
use std::collections::HashMap;

/// A moved implementation can leave behind a tree of package markers.
/// A package layout rule still checks the directory of an empty initializer.
fn member_source(query: &Query, parsed: &ParsedSource) -> bool {
    matches!(query, Query::PackageFiles(_))
        || parsed
            .module()
            .body
            .iter()
            .enumerate()
            .any(|(index, stmt)| {
                !(index == 0 && is_docstring(stmt)
                    || matches!(stmt, Stmt::Pass(_))
                    || matches!(stmt, Stmt::Expr(expr) if expr.value.is_ellipsis_literal_expr()))
            })
        || (matches!(query, Query::CommentWords(_))
            && parsed
                .parsed
                .tokens()
                .iter()
                .any(|token| token.kind() == TokenKind::Comment))
}

pub(in crate::checker) fn scope_findings(
    inputs: &PolicyInputs<'_>,
    model: &ArchitectureModel<'_>,
    meta: &[&CatalogRule],
    sources: &[(&SourceFile, &ParsedSource)],
) -> Vec<Violation> {
    let active = |code: &str| meta.iter().copied().find(|rule| rule.code == code);
    let unknown = active("meta/unknown-project-rule-package");
    let unused = active("meta/unused-project-rule-exclusion");
    let empty = active("meta/empty-project-rule-scope");
    let missing = active("meta/empty-project-rule-target");
    let mut found = Vec::new();
    if unknown.is_none() && unused.is_none() && empty.is_none() && missing.is_none() {
        return found;
    }

    // Share nested class definitions across requirements. Most rules need none.
    let mut classes = HashMap::new();
    for plan in &inputs.request.plans {
        if !inputs.configured.contains(plan.code.as_str())
            || inputs
                .request
                .domain
                .is_some_and(|domain| domain != plan.domain)
        {
            continue;
        }
        let scope = &plan.scope;
        if let Some(package) = &scope.package
            && inputs.files.package_path(package).is_none()
            && !inputs
                .files
                .sources
                .keys()
                .any(|module| is_within_pattern(module, package))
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
                    "Update the package to its current dotted name or retire the obsolete rule.",
                ));
            }
            // A missing root explains both the empty scope and any unused exclusions.
            continue;
        }
        let mut required = match (&plan.query, missing) {
            (
                Query::Class {
                    names,
                    required_async_method: Some(_),
                },
                Some(rule),
            ) => Some((names, rule)),
            _ => None,
        };
        let check_exclusions = unused.is_some() && !scope.excluded.is_empty();
        if empty.is_none() && !check_exclusions && required.is_none() {
            continue;
        }
        let Some(target) = inputs.catalog.iter().find(|rule| rule.code == plan.code) else {
            continue;
        };
        let mut reached = false;
        let mut used = vec![false; scope.excluded.len()];
        for &(source, parsed) in sources {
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
            // At equal depth, a wildcard already covers the package named in full.
            let exclusion = scope
                .excluded
                .iter()
                .enumerate()
                .filter(|(_, package)| is_within_pattern(&source.module, package))
                .min_by_key(|(_, package)| {
                    let segments = package.split('.');
                    let wildcards = segments.clone().filter(|segment| *segment == "*").count();
                    (segments.count(), Reverse(wildcards))
                });
            if let Some((index, _)) = exclusion {
                used[index] = true;
                continue;
            }
            if !reached && scope.member.is_some() && !member_source(&plan.query, parsed) {
                continue;
            }
            reached = true;
            if let Some((names, _)) = required
                && classes
                    .entry(source.module.as_str())
                    .or_insert_with(|| all_classes(parsed.module()))
                    .iter()
                    .any(|class| names.matches(class.name.as_str()))
            {
                required = None;
            }
            if required.is_none() && !check_exclusions {
                break;
            }
        }
        if !reached && let Some(rule) = empty {
            let subject = scope.describe(plan.code.clone());
            found.push(finding(
                rule, plan, None, format!("{subject} reaches no production source"),
                "Review the combined scopes, exclusions and local rule settings or retire the rule.",
            ));
        } else if reached && let Some((names, rule)) = required {
            let subject = scope.describe(format!(
                "{} matches no class {}",
                plan.code,
                names.describe()
            ));
            found.push(finding(
                rule,
                plan,
                None,
                subject,
                "Update the class selector or its scope, or retire the obsolete requirement.",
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
