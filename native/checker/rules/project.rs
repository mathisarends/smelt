//! Project-declared matchers share binding resolution and a single syntax visitor.
use super::{Finding, RuleInput};
use crate::checker::Analysis;
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::files::SourceFile;
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprContext};
use ruff_text_size::Ranged;
use serde::Deserialize;
use serde_json::json;
use std::collections::HashMap;

#[derive(Clone, Deserialize)]
pub struct Declaration {
    name: String,
    r#match: Matcher,
    message: String,
    guide: String,
}

#[derive(Clone, Deserialize)]
struct Matcher {
    target: String,
    layer: Option<String>,
    #[serde(default)]
    kind: Kind,
    #[serde(default)]
    excluded_modules: Vec<String>,
}

#[derive(Clone, Copy, Default, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Kind {
    #[default]
    Call,
    Reference,
}

impl Kind {
    fn evidence_key(self) -> &'static str {
        match self {
            Self::Call => "call",
            Self::Reference => "reference",
        }
    }
}

impl From<&Declaration> for CatalogRule {
    fn from(declaration: &Declaration) -> Self {
        Self {
            code: declaration.name.clone(),
            name: declaration.name.clone(),
            category: "project".into(),
            default_severity: "warning".into(),
            enabled_by_default: false,
            scope: "source".into(),
            requires: vec!["syntax".into()],
            declaration: Some(declaration.clone()),
        }
    }
}

struct Target<'a> {
    input: RuleInput<'a>,
    declaration: &'a Declaration,
    severity: &'a str,
}

struct Matches<'a> {
    bindings: HashMap<String, String>,
    targets: HashMap<&'a str, Vec<Target<'a>>>,
    layer: Option<&'a str>,
    found: Vec<Violation>,
}

impl<'ast> Visitor<'ast> for Matches<'_> {
    fn visit_expr(&mut self, expr: &'ast Expr) {
        let candidate = match expr {
            Expr::Call(call) => Some((Kind::Call, call.func.as_ref())),
            Expr::Name(node) if node.ctx == ExprContext::Load => Some((Kind::Reference, expr)),
            Expr::Attribute(node) if node.ctx == ExprContext::Load => Some((Kind::Reference, expr)),
            _ => None,
        };
        if let Some((kind, subject)) = candidate
            && let Some(name) = qualified_name(subject, &self.bindings)
            && let Some(targets) = self.targets.get(name.as_str())
        {
            for target in targets
                .iter()
                .filter(|target| target.declaration.r#match.kind == kind)
            {
                let (line, column) = target.input.place(expr.start());
                let (end_line, end_column) = target.input.place(expr.end());
                let mut finding = target.input.violation(Finding {
                    message: target.declaration.message.clone(),
                    line,
                    column,
                    end_line: Some(end_line),
                    end_column: Some(end_column),
                    expected: json!({(kind.evidence_key()): name}),
                    hint: target.declaration.guide.clone(),
                    fix: None,
                });
                finding.severity = target.severity.to_owned();
                finding.layer = self.layer.map(str::to_owned);
                self.found.push(finding);
            }
        }
        visitor::walk_expr(self, expr);
    }
}

pub(in crate::checker) fn check(
    rules: &[&CatalogRule],
    source: &SourceFile,
    parsed: &ParsedSource,
    layer: Option<&str>,
    analysis: &Analysis<'_>,
) -> Vec<Violation> {
    let mut targets: HashMap<&str, Vec<Target<'_>>> = HashMap::new();
    for rule in rules {
        let Some(declaration) = &rule.declaration else {
            continue;
        };
        if declaration
            .r#match
            .layer
            .as_deref()
            .is_some_and(|wanted| Some(wanted) != layer)
            || declaration.r#match.excluded_modules.iter().any(|module| {
                source.module == *module
                    || source
                        .module
                        .strip_prefix(module)
                        .is_some_and(|suffix| suffix.starts_with('.'))
            })
        {
            continue;
        }
        let Some(severity) = analysis.settings.severity(
            rule,
            analysis.project.contracts,
            &source.module,
            &source.path,
            analysis.selected,
        ) else {
            continue;
        };
        let input = RuleInput {
            rule,
            source,
            parsed,
            contracts: analysis.project.contracts,
            targets: analysis.project.targets,
            roots: analysis.project.roots,
        };
        targets
            .entry(&declaration.r#match.target)
            .or_default()
            .push(Target {
                input,
                declaration,
                severity,
            });
    }
    if targets.is_empty() {
        return Vec::new();
    }
    let module = parsed.module();
    let mut matches = Matches {
        bindings: unshadowed_bindings(&parsed.text.text, module, &[]),
        targets,
        layer,
        found: Vec::new(),
    };
    matches.visit_body(&module.body);
    matches.found
}
