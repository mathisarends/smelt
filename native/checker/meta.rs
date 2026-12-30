//! meta/unused-suppression and meta/missing-suppression-reason: inline suppressions that are unused, unknown or unexplained.
use super::analysis::edits::fix;
use super::config::{Request, errors::did_you_mean, paths::read_text, yaml::key_position};
use super::files::{FileIndex, relative_path};
use super::renames::{removal, replacement, retired_hint, safe_replacement, split};
use super::rules::CONFIG_ONLY_RULES;
use super::settings::CatalogRule;
use super::source::SourceText;
use super::suppressions::{Kind, Suppression, directive_edit, retired_edit};
use super::violation::Violation;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

/// The meta rules evaluated after filtering rather than by a rule check.
pub const META_RULES: [&str; 11] = [
    "meta/unknown-project-rule-package",
    "meta/unused-project-rule-exclusion",
    "meta/empty-project-rule-scope",
    "meta/empty-project-rule-target",
    "meta/unused-suppression",
    "meta/missing-suppression-reason",
    "meta/prefer-inline-suppression",
    "meta/missing-rule-policy",
    "meta/redundant-exclusion",
    "meta/uncovered-package-facade",
    "meta/unused-allowance",
];

pub fn redundant_exclusions(
    request: &Request,
    files: &FileIndex,
    rule: &CatalogRule,
) -> Vec<Violation> {
    let mut findings = Vec::new();
    for pattern in &request.project.exclude {
        let Some((source, number)) = files.git.redundant(&files.root, pattern) else {
            continue;
        };
        let ignore = relative_path(&files.root, &source);
        let mut key = format!("project.exclude.{pattern}");
        let mut local = key.clone();
        if !request.origins.contains_key(&key) {
            for member in request.workspace_packages.keys() {
                if let Some(tail) = pattern.strip_prefix(&format!("{member}/")) {
                    let prefix = format!("members.{member}.project.exclude");
                    if request.origins.contains_key(&format!("{prefix}.{tail}"))
                        || request.origins.contains_key(&prefix)
                    {
                        key = format!("{prefix}.{tail}");
                        local = format!("project.exclude.{tail}");
                        break;
                    }
                }
            }
        }
        let path = request.policy_source(&key);
        let position = read_text(&files.root.join(&path)).ok().and_then(|text| {
            key_position(&text, &key)
                .or_else(|| key_position(&text, &local))
                .or_else(|| key_position(&text, "project.exclude"))
        });
        let line = position.map(|pos| pos.0);
        findings.push(Violation {
            code: rule.code.clone(),
            rule: rule.name.clone(),
            category: rule.category.clone(),
            message: format!(
                "project.exclude repeats `{pattern}`, already ignored by {ignore}:{number}"
            ),
            path,
            line,
            column: position.map(|pos| pos.1),
            end_line: line,
            end_column: None,
            source_module: None,
            target_module: None,
            import_chain: Vec::new(),
            feature: None,
            layer: None,
            edge: Some(pattern.clone()),
            expected: json!({"path": pattern, "gitignore": ignore, "line": number}),
            hint: Some(format!(
                "Remove `{pattern}` from project.exclude. Keep the Git ignore rule."
            )),
            fix: None,
        });
    }
    findings
}

/// What meta/unused-suppression and meta/missing-suppression-reason need to judge the suppressions of a run.
pub struct SuppressionAudit<'a> {
    /// meta/unused-suppression when active.
    pub unused: Option<&'a CatalogRule>,
    /// meta/missing-suppression-reason when active.
    pub reason: Option<&'a CatalogRule>,
    /// The rules a full run with this configuration executes.
    pub enabled: HashSet<&'a str>,
    /// The rules this run executed.
    pub checked: HashSet<&'a str>,
    pub names: &'a HashMap<&'a str, &'a str>,
}

impl SuppressionAudit<'_> {
    pub fn is_active(&self) -> bool {
        self.unused.is_some() || self.reason.is_some()
    }

    /// The meta findings of one file's suppressions, given how many findings each
    /// one hid and the findings no directive hid.
    pub fn findings(
        &self,
        path: &str,
        text: &SourceText,
        suppressions: &[Suppression],
        usage: &[usize],
        remaining: &[Violation],
    ) -> Vec<Violation> {
        let mut found = Vec::new();
        for (suppression, used) in suppressions.iter().zip(usage) {
            if let Some(rule) = self.reason
                && suppression.reason.is_none()
            {
                found.push(violation(
                    rule,
                    path,
                    suppression,
                    "suppression without a reason".to_owned(),
                    Value::Null,
                    "Append ` -- <why this exception is acceptable>` to the comment.".to_owned(),
                    None,
                ));
            }
            let Some(rule) = self.unused else {
                continue;
            };
            let name = &suppression.selector;
            if suppression.kind == Kind::File || name.is_empty() || name.contains(',') {
                found.push(violation(
                    rule, path, suppression,
                    "invalid inline suppression".to_owned(), Value::Null,
                    "Name one full rule and give a reason. Move file exceptions to a scoped YAML ignore entry.".to_owned(),
                    None,
                ));
            } else if suppression.kind == Kind::Next && !suppression.alone {
                found.push(violation(
                    rule, path, suppression,
                    "invalid inline suppression".to_owned(), Value::Null,
                    format!("Write `ignore[{name}]`. Beside code it covers that statement, on its own line the next one."),
                    None,
                ));
            } else if let Some(code) = &suppression.rule
                && CONFIG_ONLY_RULES.contains(&code.as_str())
            {
                found.push(violation(
                    rule, path, suppression,
                    format!("{name} cannot be suppressed inline"), Value::Null,
                    format!("{name} takes exceptions only from a scoped `ignore` entry in smelt.yml, with the reason there. Remove this directive."),
                    None,
                ));
            } else if let Some(code) = &suppression.rule {
                if *used == 0
                    && suppression.reason.is_some()
                    && (!self.enabled.contains(code.as_str())
                        || self.checked.contains(code.as_str()))
                {
                    found.push(unused(rule, path, text, suppression, remaining));
                } else if suppression.kind == Kind::Next {
                    found.push(violation(
                        rule, path, suppression,
                        format!("`ignore-next` is retired ({name})"), Value::Null,
                        "Write `ignore`; on its own line it covers the next statement. `smelt check --fix` updates the comment.".to_owned(),
                        retired_edit(text, suppression)
                            .map(|edit| fix("safe", "Replace ignore-next by ignore", vec![edit])),
                    ));
                }
            } else {
                found.push(violation(
                    rule,
                    path,
                    suppression,
                    format!("unknown suppression identifiers ({name})"),
                    json!({"unknown_identifiers": [name]}),
                    self.unknown_hint(name),
                    unknown_fix(text, suppression),
                ));
            }
        }
        found
    }

    fn unknown_hint(&self, name: &str) -> String {
        if let Some((replacement, _)) = self
            .names
            .iter()
            .find(|(_, code)| code.eq_ignore_ascii_case(name))
        {
            return format!("Use the full rule name {replacement}.");
        }
        // `smelt config migrate` leaves source comments alone, so name the repair here.
        if let Some(reason) = removal(name) {
            return format!(
                "{name} was removed because {reason}; `smelt check --fix` deletes it from the comment."
            );
        }
        if let Some(targets) = split(name) {
            return format!(
                "{name} was split. Use the rule for this argument in the comment ({})",
                targets.join(", ")
            );
        }
        if let Some(target) = safe_replacement(name) {
            return format!("{name} is now {target}; `smelt check --fix` updates the comment.");
        }
        if let Some(target) = replacement(name) {
            return format!(
                "{name} is now part of {target}; write that name if the exception should cover every finding of the rule."
            );
        }
        let retired = retired_hint(name, self.names);
        if !retired.is_empty() {
            return format!("{name}{retired}.");
        }
        let names = self.names.keys().copied().collect::<Vec<_>>();
        let suggestion = did_you_mean(name, &names);
        if suggestion.is_empty() {
            return "Use one full rule name from 'smelt rules'.".to_owned();
        }
        format!("{name}{suggestion}.")
    }
}

/// A directive that hides nothing, and where a finding of its rule nearby is.
///
/// A misplaced directive keeps its reason: the finding names the line it
/// covers and the line of the finding, and offers no removal.
fn unused(
    rule: &CatalogRule,
    path: &str,
    text: &SourceText,
    suppression: &Suppression,
    remaining: &[Violation],
) -> Violation {
    let name = &suppression.selector;
    let misplaced = suppression.near.and_then(|(first, last)| {
        remaining
            .iter()
            .filter(|item| Some(&item.code) == suppression.rule.as_ref())
            .filter_map(|item| item.line)
            .filter(|line| (first..=last).contains(line))
            .min()
    });
    let Some(line) = misplaced else {
        let edit = directive_edit(text, suppression, None);
        return violation(
            rule,
            path,
            suppression,
            format!("unused suppression ({name})"),
            Value::Null,
            "Remove the suppression; nothing on this statement needs it.".to_owned(),
            edit.map(|edit| fix("safe", "Remove the unused suppression", vec![edit])),
        );
    };
    let hint = if suppression.alone {
        format!(
            "This directive covers {}, but the finding is on line {line}. Put it directly \
             above that statement; only comment lines may stand between them.",
            suppression.covered_lines()
        )
    } else {
        format!(
            "This directive covers {}, but the finding is on line {line}. Move it to \
             the end of line {line}.",
            suppression.covered_lines()
        )
    };
    violation(
        rule,
        path,
        suppression,
        format!("unused suppression ({name})"),
        json!({"covers": suppression.covered_lines(), "finding_line": line}),
        hint,
        None,
    )
}

#[allow(clippy::too_many_arguments)]
fn violation(
    rule: &CatalogRule,
    path: &str,
    suppression: &Suppression,
    message: String,
    expected: Value,
    hint: String,
    fix: Option<Value>,
) -> Violation {
    Violation {
        code: rule.code.clone(),
        rule: rule.name.clone(),
        category: rule.category.clone(),
        message,
        path: path.to_owned(),
        line: Some(suppression.line),
        column: Some(suppression.column + 1),
        end_line: Some(suppression.line),
        end_column: None,
        source_module: None,
        target_module: None,
        import_chain: Vec::new(),
        feature: None,
        layer: None,
        edge: None,
        expected,
        hint: Some(hint),
        fix,
    }
}

/// Never turn a list or ambiguous legacy identifier into a broader exception.
fn unknown_fix(text: &SourceText, suppression: &Suppression) -> Option<Value> {
    if removal(&suppression.selector).is_some() {
        let edit = directive_edit(text, suppression, None)?;
        return Some(fix("safe", "Remove the removed rule name", vec![edit]));
    }
    if let Some(replacement) = safe_replacement(&suppression.selector) {
        let edit = directive_edit(text, suppression, Some(replacement))?;
        return Some(fix("safe", "Replace the retired rule name", vec![edit]));
    }
    let edit = directive_edit(text, suppression, None)?;
    Some(fix("display", "Remove the unknown identifier", vec![edit]))
}
