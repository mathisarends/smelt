//! The scoped `ignore` entries of `smelt.yml`: the findings they hide, and the entries that hide none.
use super::STRICT_COVERAGE;
use super::config::{IgnoreEntry, Request};
use super::meta::SuppressionAudit;
use super::patterns::{ModulePattern, PathPattern};
use super::settings::{CatalogRule, Settings};
use super::violation::Violation;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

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

    /// How many findings the entries hid, each entry's count for the coverage
    /// report, and an unused-suppression finding per entry that hid nothing.
    ///
    /// An entry is judged only when `unused` is set, which a scoped run never
    /// does, and when the run executed every enabled rule the entry names.
    pub fn usage(
        &self,
        request: &Request,
        audit: &SuppressionAudit<'_>,
        unused: Option<(&CatalogRule, &str)>,
    ) -> (usize, Vec<Value>, Vec<Violation>) {
        let mut total = 0;
        let mut usage = Vec::with_capacity(self.entries.len());
        let mut found = Vec::new();
        for rule in &self.entries {
            let entry = rule.entry;
            let hidden = rule.hidden.load(Ordering::Relaxed);
            total += hidden;
            let source = request.policy_source(&entry.key);
            usage.push(json!({
                "key": entry.key, "source": source, "rule": entry.rule,
                "modules": entry.modules, "paths": entry.paths, "reason": entry.reason,
                "ignored": hidden,
            }));
            let checked = rule
                .codes
                .iter()
                .filter(|code| audit.enabled.contains(code.as_str()))
                .all(|code| audit.checked.contains(code.as_str()));
            let used = hidden > 0 || rule.excluded.load(Ordering::Relaxed);
            if let Some((meta, severity)) = unused.filter(|_| !used && checked) {
                found.push(Violation {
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
        (total, usage, found)
    }
}
