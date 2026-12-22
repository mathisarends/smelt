//! The scoped `ignore` entries of `smelt.yml`: the findings they hide, and the entries that hide none.
use super::STRICT_COVERAGE;
use super::config::{IgnoreEntry, Request};
use super::coverage_report::OmittedMember;
use super::patterns::{ModulePattern, PathPattern};
use super::rule_policy::rules_with_policy;
use super::rules::reads_one_file;
use super::settings::{CatalogRule, Settings};
use super::violation::Violation;
use serde_json::{Value, json};
use std::collections::{BTreeSet, HashSet};
use std::iter::once;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

/// What a run checked, which decides the entries it may call unused.
pub struct CheckedScope<'a> {
    /// The rules a full run with this configuration executes.
    pub enabled: HashSet<&'a str>,
    /// The rules this run executed.
    pub executed: HashSet<&'a str>,
    /// The workspace members with files the run does not know.
    pub omitted: &'a [OmittedMember],
}

impl CheckedScope<'_> {
    /// Whether the run executed every enabled rule that decides if `entry` is in use.
    fn ran_rules_of(&self, entry: &IgnoreRule<'_>) -> bool {
        entry
            .codes
            .iter()
            .flat_map(|code| once(code.as_str()).chain(companions(code)))
            .all(|code| !self.enabled.contains(code) || self.executed.contains(code))
    }

    /// Whether the run knows every file that decides if `entry` is in use.
    ///
    /// An omitted member matters to an entry that can match its files, and to every
    /// rule that also reads other modules, such as those that import the file.
    fn knows_files_of(&self, entry: &IgnoreRule<'_>) -> Result<bool, String> {
        if self.omitted.is_empty() {
            return Ok(true);
        }
        let reads_others = entry
            .codes
            .iter()
            .any(|code| self.enabled.contains(code.as_str()) && !reads_one_file(code));
        if reads_others {
            return Ok(false);
        }
        for member in self.omitted {
            if member.is_reached_by(entry.entry)? {
                return Ok(false);
            }
        }
        Ok(true)
    }
}

/// The other rules that must run before an entry for `code` can be called unused.
///
/// Two meta rules report on other rules, so they find nothing about a rule the run
/// left out. meta/uncovered-package-facade also reads the entries for
/// api/prefer-facade-import, which are in use while they leave out a caller.
fn companions(code: &str) -> Vec<&'static str> {
    match code {
        "meta/uncovered-package-facade" => vec!["api/prefer-facade-import"],
        "api/prefer-facade-import" => vec!["meta/uncovered-package-facade"],
        "meta/missing-rule-policy" => rules_with_policy().collect(),
        _ => Vec::new(),
    }
}

/// What the entries of a run hid.
#[derive(Default)]
pub struct IgnoreUsage {
    /// How many findings the entries hid.
    pub ignored: usize,
    /// Each entry with its count, for the coverage report.
    pub entries: Vec<Value>,
    /// The keys of the entries that hid nothing, but an omitted member may need them.
    pub unjudged: Vec<String>,
    /// A meta/unused-suppression finding per entry that hid nothing.
    pub unused: Vec<Violation>,
}

pub struct Ignores<'a> {
    pub entries: Vec<IgnoreRule<'a>>,
}

pub struct IgnoreRule<'a> {
    entry: &'a IgnoreEntry,
    pub codes: BTreeSet<String>,
    modules: Vec<ModulePattern>,
    pub paths: Vec<PathPattern>,
    /// The findings this entry hid; one an earlier entry hides is not counted again.
    hidden: AtomicUsize,
    /// Whether the entry left out evidence another rule reads, which uses it too.
    excluded: AtomicBool,
}

impl<'a> Ignores<'a> {
    pub fn new(request: &'a Request, settings: &Settings) -> Result<Self, String> {
        let mut entries = Vec::with_capacity(request.ignore_entries.len());
        for entry in &request.ignore_entries {
            entries.push(IgnoreRule {
                entry,
                hidden: AtomicUsize::new(0),
                excluded: AtomicBool::new(false),
                codes: settings.matching_codes(&entry.rule),
                modules: entry
                    .modules
                    .iter()
                    .map(|pattern| ModulePattern::new(pattern))
                    .collect::<Result<_, _>>()?,
                paths: entry
                    .paths
                    .iter()
                    .map(|pattern| PathPattern::new(pattern))
                    .collect::<Result<_, _>>()?,
            });
        }
        Ok(Self { entries })
    }

    /// The first entry that matches `violation`.
    fn matching(&self, violation: &Violation) -> Option<&IgnoreRule<'a>> {
        // Strict coverage cannot be ignored; reasoned exclusions are the only way out.
        if violation.code == STRICT_COVERAGE {
            return None;
        }
        self.entries.iter().find(|entry| {
            entry.codes.contains(&violation.code)
                && (violation
                    .source_module
                    .as_deref()
                    .is_some_and(|module| entry.modules.iter().any(|p| p.matches(module)))
                    || entry.paths.iter().any(|p| p.matches(&violation.path)))
        })
    }

    /// Whether an entry matches `violation`, without counting it as hidden.
    pub fn covers(&self, violation: &Violation) -> bool {
        self.matching(violation).is_some()
    }

    /// Whether an entry leaves out `evidence`, a finding another rule reads; the
    /// entry is then in use although it hides no finding.
    pub fn excludes(&self, evidence: &Violation) -> bool {
        self.matching(evidence)
            .inspect(|entry| entry.excluded.store(true, Ordering::Relaxed))
            .is_some()
    }

    /// Whether an entry hides the finding `violation`, counted on that entry.
    pub fn hides(&self, violation: &Violation) -> bool {
        self.matching(violation)
            .inspect(|entry| {
                entry.hidden.fetch_add(1, Ordering::Relaxed);
            })
            .is_some()
    }

    /// What each entry hid, and the entries that hid nothing.
    ///
    /// An entry is judged only when `unused` is set, which a scoped run never does,
    /// and when `scope` holds every rule and file that decides whether it is in use.
    pub fn usage(
        &self,
        request: &Request,
        scope: &CheckedScope<'_>,
        unused: Option<(&CatalogRule, &str)>,
    ) -> Result<IgnoreUsage, String> {
        let mut usage = IgnoreUsage::default();
        for rule in &self.entries {
            let entry = rule.entry;
            let hidden = rule.hidden.load(Ordering::Relaxed);
            usage.ignored += hidden;
            let source = request.policy_source(&entry.key);
            usage.entries.push(json!({
                "key": entry.key, "source": source, "rule": entry.rule,
                "modules": entry.modules, "paths": entry.paths, "reason": entry.reason,
                "ignored": hidden,
            }));
            let used = hidden > 0 || rule.excluded.load(Ordering::Relaxed);
            if let Some((meta, severity)) = unused.filter(|_| !used && scope.ran_rules_of(rule)) {
                if !scope.knows_files_of(rule)? {
                    usage.unjudged.push(entry.key.clone());
                    continue;
                }
                usage.unused.push(Violation {
                    code: meta.code.clone(),
                    rule: meta.name.clone(),
                    category: meta.category.clone(),
                    severity: severity.to_owned(),
                    message: format!("unused ignore entry {} ({})", entry.key, entry.rule),
                    path: source,
                    line: None,
                    column: None,
                    end_line: None,
                    end_column: None,
                    source_module: None,
                    target_module: None,
                    import_chain: Vec::new(),
                    feature: None,
                    layer: None,
                    edge: None,
                    expected: json!({
                        "key": entry.key, "rule": entry.rule, "modules": entry.modules,
                        "paths": entry.paths, "reason": entry.reason,
                    }),
                    hint: Some(
                        if rule.codes.iter().all(|code| code == STRICT_COVERAGE) {
                            "Strict coverage cannot be ignored. Give the files a policy \
                             or a reasoned `project.exclude` entry, then remove this entry."
                        } else {
                            "Remove the entry; no finding of its rule lies in its paths or \
                             modules. A pattern that matches no file hides nothing."
                        }
                        .to_owned(),
                    ),
                    fix: None,
                });
            }
        }
        Ok(usage)
    }
}
