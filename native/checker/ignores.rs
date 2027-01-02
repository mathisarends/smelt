//! The scoped `ignore` entries of `smelt.yml`: the findings they hide, the entries that hide none and those that belong beside the code.
use super::STRICT_COVERAGE;
use super::config::{IgnoreEntry, Request};
use super::coverage_report::OmittedMember;
use super::meta::META_RULES;
use super::patterns::{ModulePattern, PathPattern};
use super::rule_policy::rules_with_policy;
use super::rules::{CONFIG_ONLY_RULES, MODULE_WIDE_RULES, reads_one_file};
use super::settings::{CatalogRule, Settings};
use super::violation::Violation;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::iter::once;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

/// How many places an entry may hide before one shared reason in YAML reads better
/// than a comment beside each of them.
const MAX_INLINE_PLACES: usize = 3;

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
    /// The keys of the entries with an unused pattern that an omitted member may need.
    pub unjudged: Vec<String>,
    /// A meta/unused-suppression finding per entry that hid nothing, and per pattern
    /// that hid nothing in the other entries.
    pub unused: Vec<Violation>,
    /// A meta/prefer-inline-suppression finding per entry that hid only a few places.
    pub inline: Vec<Violation>,
}

/// The meta rules that judge entries, each when active.
pub struct EntryRules<'a> {
    /// meta/unused-suppression.
    pub unused: Option<&'a CatalogRule>,
    /// meta/prefer-inline-suppression.
    pub inline: Option<&'a CatalogRule>,
}

pub struct Ignores<'a> {
    pub entries: Vec<IgnoreRule<'a>>,
}

/// A path or module pattern of an entry.
struct Tracked<P> {
    pattern: P,
    /// Whether it matched a finding, or evidence another rule reads, that the entry hid.
    used: AtomicBool,
}

impl<P> Tracked<P> {
    fn new(pattern: P) -> Self {
        Self {
            pattern,
            used: AtomicBool::new(false),
        }
    }

    fn mark(&self) {
        self.used.store(true, Ordering::Relaxed);
    }

    fn is_unused(&self) -> bool {
        !self.used.load(Ordering::Relaxed)
    }
}

pub struct IgnoreRule<'a> {
    entry: &'a IgnoreEntry,
    pub codes: BTreeSet<String>,
    modules: Vec<Tracked<ModulePattern>>,
    paths: Vec<Tracked<PathPattern>>,
    hidden: Mutex<Hidden>,
}

/// The findings an entry hid; one an earlier entry hides is not counted again.
#[derive(Default)]
struct Hidden {
    by_path: BTreeMap<String, usize>,
    /// The path and line of each finding that a comment beside the code can hide.
    places: BTreeSet<(String, usize)>,
    /// Whether the entry also hid something no such comment reaches.
    needs_entry: bool,
}

/// Whether a comment beside the code can hide `violation` and keeps doing so when
/// unrelated code in the file changes.
fn accepts_comment(violation: &Violation) -> bool {
    let code = violation.code.as_str();
    violation.path.ends_with(".py")
        && !META_RULES.contains(&code)
        && !CONFIG_ONLY_RULES.contains(&code)
        && !MODULE_WIDE_RULES.contains(&code)
}

impl<'a> IgnoreRule<'a> {
    pub fn matches_path(&self, path: &str) -> bool {
        self.paths.iter().any(|item| item.pattern.matches(path))
    }

    fn matches_module(&self, module: &str) -> bool {
        self.modules.iter().any(|item| item.pattern.matches(module))
    }

    /// Mark every pattern that covers `violation`, so overlapping ones all count as used.
    fn mark(&self, violation: &Violation) {
        self.paths
            .iter()
            .filter(|item| item.pattern.matches(&violation.path))
            .for_each(Tracked::mark);
        if let Some(module) = violation.source_module.as_deref() {
            self.modules
                .iter()
                .filter(|item| item.pattern.matches(module))
                .for_each(Tracked::mark);
        }
    }

    /// The places this entry hid when a comment beside each of them can replace it.
    ///
    /// A wildcard or a directory states a convention for a group of files, and a comment
    /// names one rule rather than a family.
    fn inline_places(&self) -> Option<Vec<(String, usize)>> {
        let entry = self.entry;
        let names_modules = entry.modules.iter().all(|module| !module.contains('*'));
        let names_files = entry
            .paths
            .iter()
            .all(|path| path.ends_with(".py") && !path.contains(['*', '?']));
        let hidden = self.hidden.lock().expect("ignore counts");
        let few = (1..=MAX_INLINE_PLACES).contains(&hidden.places.len());
        (self.codes.len() == 1 && names_modules && names_files && few && !hidden.needs_entry)
            .then(|| hidden.places.iter().cloned().collect())
    }

    /// Each pattern that hid nothing, after the kind of its list.
    fn unused_patterns(&self) -> Vec<(&'static str, &'a str)> {
        let entry = self.entry;
        let paths = entry
            .paths
            .iter()
            .zip(&self.paths)
            .filter(|(_, item)| item.is_unused())
            .map(|(pattern, _)| ("path", pattern.as_str()));
        let modules = entry
            .modules
            .iter()
            .zip(&self.modules)
            .filter(|(_, item)| item.is_unused())
            .map(|(pattern, _)| ("module", pattern.as_str()));
        paths.chain(modules).collect()
    }
}

impl<'a> Ignores<'a> {
    pub fn new(request: &'a Request, settings: &Settings) -> Result<Self, String> {
        let mut entries = Vec::with_capacity(request.ignore_entries.len());
        for entry in &request.ignore_entries {
            entries.push(IgnoreRule {
                entry,
                hidden: Mutex::default(),
                codes: settings.matching_codes(&entry.rule),
                modules: entry
                    .modules
                    .iter()
                    .map(|pattern| ModulePattern::new(pattern).map(Tracked::new))
                    .collect::<Result<_, _>>()?,
                paths: entry
                    .paths
                    .iter()
                    .map(|pattern| PathPattern::new(pattern).map(Tracked::new))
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
                    .is_some_and(|module| entry.matches_module(module))
                    || entry.matches_path(&violation.path))
        })
    }

    /// Whether an entry names the rule `code`.
    pub fn names_rule(&self, code: &str) -> bool {
        self.entries.iter().any(|entry| entry.codes.contains(code))
    }

    /// Whether an entry matches `violation`, without counting it as hidden.
    pub fn covers(&self, violation: &Violation) -> bool {
        self.matching(violation).is_some()
    }

    /// Whether an entry leaves out `evidence`, a finding another rule reads; the
    /// entry is then in use although it hides no finding.
    pub fn excludes(&self, evidence: &Violation) -> bool {
        self.matching(evidence)
            .inspect(|entry| {
                entry.hidden.lock().expect("ignore counts").needs_entry = true;
                entry.mark(evidence);
            })
            .is_some()
    }

    /// Whether an entry hides the finding `violation`, counted on that entry.
    pub fn hides(&self, violation: &Violation) -> bool {
        self.matching(violation)
            .inspect(|entry| {
                let mut hidden = entry.hidden.lock().expect("ignore counts");
                *hidden.by_path.entry(violation.path.clone()).or_default() += 1;
                match violation.line.filter(|_| accepts_comment(violation)) {
                    Some(line) => {
                        hidden.places.insert((violation.path.clone(), line));
                    }
                    None => hidden.needs_entry = true,
                }
                entry.mark(violation);
            })
            .is_some()
    }

    /// What each entry hid, the entries and patterns that hid nothing, and the
    /// entries that belong beside the code.
    ///
    /// An entry is judged only by the `rules` that are set, which a scoped run never
    /// does, and when `scope` holds every rule and file that decides about it.
    pub fn usage(
        &self,
        request: &Request,
        scope: &CheckedScope<'_>,
        rules: &EntryRules<'_>,
    ) -> Result<IgnoreUsage, String> {
        let mut usage = IgnoreUsage::default();
        for rule in &self.entries {
            let entry = rule.entry;
            let counts = rule.hidden.lock().expect("ignore counts").by_path.clone();
            let hidden: usize = counts.values().sum();
            usage.ignored += hidden;
            let source = request.policy_source(&entry.key);
            usage.entries.push(json!({
                "key": entry.key, "source": source, "rule": entry.rule,
                "modules": entry.modules, "paths": entry.paths, "reason": entry.reason,
                "ignored": hidden, "ignored_by_path": counts,
            }));
            if let Some(meta) = rules.inline
                && let Some(places) = rule.inline_places()
                && scope.knows_files_of(rule)?
            {
                usage
                    .inline
                    .push(inline_finding(meta, source.clone(), entry, &places));
            }
            let idle = rule.unused_patterns();
            let Some(meta) = rules
                .unused
                .filter(|_| !idle.is_empty() && scope.ran_rules_of(rule))
            else {
                continue;
            };
            if !scope.knows_files_of(rule)? {
                usage.unjudged.push(entry.key.clone());
                continue;
            }
            if idle.len() == entry.paths.len() + entry.modules.len() {
                let hint = if rule.codes.iter().all(|code| code == STRICT_COVERAGE) {
                    "Strict coverage cannot be ignored. Give the files a policy \
                     or a reasoned `project.exclude` entry, then remove this entry."
                } else {
                    "Remove the entry; no finding of its rule lies in its paths or \
                     modules. A pattern that matches no file hides nothing."
                };
                let message = format!("unused ignore entry {} ({})", entry.key, entry.rule);
                let expected = json!({
                    "key": entry.key, "rule": entry.rule, "modules": entry.modules,
                    "paths": entry.paths, "reason": entry.reason,
                });
                usage
                    .unused
                    .push(finding(meta, source, message, expected, hint));
                continue;
            }
            for (kind, pattern) in idle {
                let message = format!(
                    "unused {kind} \"{pattern}\" in ignore entry {} ({})",
                    entry.key, entry.rule
                );
                let expected = json!({
                    "key": entry.key, "rule": entry.rule, format!("{kind}s"): [pattern],
                    "reason": entry.reason,
                });
                let hint = "Remove this pattern and keep the rest of the entry, which is in use. \
                            A pattern that matches no file hides nothing.";
                usage
                    .unused
                    .push(finding(meta, source.clone(), message, expected, hint));
            }
        }
        Ok(usage)
    }
}

/// The meta/prefer-inline-suppression finding about `entry` in the configuration file `path`.
fn inline_finding(
    rule: &CatalogRule,
    path: String,
    entry: &IgnoreEntry,
    places: &[(String, usize)],
) -> Violation {
    let listed: Vec<String> = places
        .iter()
        .map(|(path, line)| format!("{path}:{line}"))
        .collect();
    let (count, target) = match places.len() {
        1 => ("one place".to_owned(), "the statement"),
        count => (format!("{count} places"), "each statement"),
    };
    let message = format!(
        "ignore entry {} ({}) covers only {count}: {}",
        entry.key,
        entry.rule,
        listed.join(", ")
    );
    let expected = json!({
        "key": entry.key, "rule": entry.rule, "reason": entry.reason,
        "places": places
            .iter()
            .map(|(path, line)| json!({"path": path, "line": line}))
            .collect::<Vec<_>>(),
    });
    let reason: Vec<&str> = entry.reason.split_whitespace().collect();
    let hint = format!(
        "Write `# smelt: ignore[{}] -- {}` on its own line directly above {target}, then \
         remove the entry. The entry also hides every later finding of its rule in these files.",
        entry.rule,
        reason.join(" ")
    );
    finding(rule, path, message, expected, &hint)
}

/// A finding of the meta rule `rule` about the configuration file `path`.
fn finding(
    rule: &CatalogRule,
    path: String,
    message: String,
    expected: Value,
    hint: &str,
) -> Violation {
    Violation {
        code: rule.code.clone(),
        rule: rule.name.clone(),
        category: rule.category.clone(),
        message,
        path,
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
        expected,
        hint: Some(hint.to_owned()),
        fix: None,
    }
}
