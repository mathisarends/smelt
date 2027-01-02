//! The imports of a cycle that an `ignore` comment or entry accepts.
use super::{Graph, Node};
use crate::checker::analysis::imports::ImportDetail;
use crate::checker::rules::dependencies::{GraphContext, ImportFinding, import_violation};
use crate::checker::settings::CatalogRule;
use crate::checker::suppressions::{self, Suppression};
use crate::checker::violation::Violation;
use serde_json::json;
use std::collections::{BTreeSet, HashMap};

/// An import statement's place and target, which tell it apart from every other.
type Place<'a> = (&'a str, usize, usize, &'a str);

/// Judges the imports of cycles, and only those: a project without one reads no comment.
pub(super) struct Accepted<'r, 'c> {
    rule: &'r CatalogRule,
    context: &'r GraphContext<'c>,
    /// Whether a YAML entry names the rule.
    has_entry: bool,
    /// The comments about the rule by module, read once a cycle needs them.
    comments: Option<HashMap<&'r str, Vec<Suppression>>>,
    judged: HashMap<Place<'r>, bool>,
    /// A finding for each accepted import. Its comment or entry hides it later, which
    /// counts the exception as used.
    pub(super) findings: Vec<Violation>,
}

impl<'r, 'c> Accepted<'r, 'c> {
    pub(super) fn new(rule: &'r CatalogRule, context: &'r GraphContext<'c>) -> Self {
        Self {
            rule,
            context,
            has_entry: context.ignores.names_rule(&rule.code),
            comments: None,
            judged: HashMap::new(),
            findings: Vec::new(),
        }
    }

    /// `graph` without its accepted imports, or `None` when its cycles have none.
    ///
    /// Every exception is judged against the whole graph, so several on one cycle are
    /// all in use and removing an unused one never brings a cycle back.
    pub(super) fn remove_from(
        &mut self,
        graph: &Graph<'r>,
        cyclic: &[BTreeSet<Node>],
    ) -> Option<Graph<'r>> {
        let (rule, context) = (self.rule, self.context);
        let comments = self
            .comments
            .get_or_insert_with(|| comments_about(rule, context));
        if comments.is_empty() && !self.has_entry {
            return None;
        }
        let mut found = false;
        for component in cyclic {
            for (from, to) in graph.edges_within(component) {
                for detail in graph.edge(from, to) {
                    found |= self.accepts(detail);
                }
            }
        }
        found.then(|| graph.keeping(|detail| !self.judged.get(&place(detail)).unwrap_or(&false)))
    }

    fn accepts(&mut self, detail: &'r ImportDetail) -> bool {
        if let Some(&accepted) = self.judged.get(&place(detail)) {
            return accepted;
        }
        let finding = self.accepted_finding(detail);
        let accepted = finding.is_some();
        self.judged.insert(place(detail), accepted);
        self.findings.extend(finding);
        accepted
    }

    fn accepted_finding(&self, detail: &'r ImportDetail) -> Option<Violation> {
        let comments = self
            .comments
            .as_ref()
            .and_then(|comments| comments.get(detail.importer.as_str()))
            .map_or(&[][..], Vec::as_slice);
        if !self.has_entry && comments.is_empty() {
            return None;
        }
        let finding = import_violation(
            self.rule,
            self.context,
            detail,
            ImportFinding {
                message: "accepted import of a cycle".to_owned(),
                expected: json!({}),
                hint: None,
                chain: Vec::new(),
                edge: None,
            },
        );
        let accepted = comments.iter().any(|comment| comment.matches(&finding))
            || self.context.ignores.covers(&finding);
        accepted.then_some(finding)
    }
}

/// The comments about `rule` in every module that names it.
fn comments_about<'r>(
    rule: &CatalogRule,
    context: &GraphContext<'r>,
) -> HashMap<&'r str, Vec<Suppression>> {
    let names = HashMap::from([(rule.name.as_str(), rule.code.as_str())]);
    context
        .sources
        .iter()
        .filter(|(_, parsed)| parsed.text.text.contains(&rule.name))
        .map(|(source, parsed)| {
            let comments = suppressions::parse(parsed, &source.module, source.is_package)
                .into_iter()
                .map(|comment| comment.resolve_names(&names))
                .collect();
            (source.module.as_str(), comments)
        })
        .collect()
}

fn place(detail: &ImportDetail) -> Place<'_> {
    (
        &detail.importer,
        detail.line,
        detail.column,
        &detail.imported,
    )
}
