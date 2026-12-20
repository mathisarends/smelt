//! Feed existing checker indexes into the plan engine once per source.
use super::engine::Fact;
use super::plan::{Plan, Query};
use crate::checker::Analysis;
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::token::TokenKind;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::{Ranged, TextRange};
use serde_json::json;
use std::collections::HashMap;

struct Target<'a> {
    input: RuleInput<'a>,
    plan: &'a Plan,
    severity: &'a str,
}

#[derive(Default)]
struct Scan<'a> {
    layer: Option<&'a str>,
    comments: Vec<Target<'a>>,
    classes: Vec<Target<'a>>,
    calls: HashMap<&'a str, Vec<Target<'a>>>,
    bindings: HashMap<String, String>,
    found: Vec<Violation>,
}

fn evaluate(
    targets: &[Target<'_>],
    fact: Fact<'_>,
    range: TextRange,
    layer: Option<&str>,
    found: &mut Vec<Violation>,
) {
    for target in targets {
        let Some(hit) = target.plan.query.evaluate(&fact) else {
            continue;
        };
        let (line, column) = target.input.place(range.start());
        let (end_line, end_column) = target.input.place(range.end());
        let mut violation = target.input.violation(Finding {
            message: hit.message,
            line,
            column,
            end_line: Some(end_line),
            end_column: Some(end_column),
            expected: json!({(hit.evidence): hit.value}),
            hint: target.plan.hint.clone(),
            fix: None,
        });
        violation.severity = target.severity.to_owned();
        violation.layer = layer.map(str::to_owned);
        found.push(violation);
    }
}

impl<'ast> Visitor<'ast> for Scan<'_> {
    fn visit_stmt(&mut self, stmt: &'ast Stmt) {
        if let Stmt::ClassDef(class) = stmt
            && !self.classes.is_empty()
        {
            let methods: Vec<_> = class
                .body
                .iter()
                .filter_map(|stmt| match stmt {
                    Stmt::FunctionDef(method) if method.is_async => Some(method.name.as_str()),
                    _ => None,
                })
                .collect();
            let fact = Fact::Class {
                name: class.name.as_str(),
                async_methods: &methods,
            };
            evaluate(
                &self.classes,
                fact,
                class.name.range(),
                self.layer,
                &mut self.found,
            );
        }
        visitor::walk_stmt(self, stmt);
    }

    fn visit_expr(&mut self, expr: &'ast Expr) {
        if let Expr::Call(call) = expr
            && !self.calls.is_empty()
            && let Some(name) = qualified_name(&call.func, &self.bindings)
            && let Some(targets) = self.calls.get(name.as_str())
        {
            evaluate(
                targets,
                Fact::Call(&name),
                expr.range(),
                self.layer,
                &mut self.found,
            );
        }
        visitor::walk_expr(self, expr);
    }
}

pub(in crate::checker) fn check(
    rules: &[(&CatalogRule, &Plan)],
    source: &SourceFile,
    parsed: &ParsedSource,
    layer: Option<&str>,
    files: &FileIndex,
    analysis: &Analysis<'_>,
) -> Vec<Violation> {
    let mut scan = Scan {
        layer,
        ..Scan::default()
    };
    for &(rule, plan) in rules {
        if plan
            .layer
            .as_deref()
            .is_some_and(|wanted| Some(wanted) != layer)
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
        let project = analysis.project;
        let input = RuleInput {
            rule,
            source,
            parsed,
            contracts: project.contracts,
            targets: project.targets,
            roots: project.roots,
        };
        let target = Target {
            input,
            plan,
            severity,
        };
        match &plan.query {
            Query::Class { .. } => scan.classes.push(target),
            Query::CommentWords(_) => scan.comments.push(target),
            Query::ImportedCall(name) => scan.calls.entry(name).or_default().push(target),
            Query::PackageFiles(_) if source.is_package => {
                let has_file = |file: &str| {
                    let stem = file.trim_end_matches(".py");
                    stem == "__init__"
                        || files
                            .sources
                            .get(&format!("{}.{stem}", source.module))
                            .is_some_and(|child| !child.is_package)
                };
                evaluate(
                    &[target],
                    Fact::Package {
                        has_file: &has_file,
                    },
                    TextRange::default(),
                    layer,
                    &mut scan.found,
                );
            }
            Query::PackageFiles(_) => {}
        }
    }
    if !scan.comments.is_empty() {
        for token in parsed.parsed.tokens() {
            if token.kind() == TokenKind::Comment {
                let text = &parsed.text.text[token.range()];
                evaluate(
                    &scan.comments,
                    Fact::Comment(text),
                    token.range(),
                    layer,
                    &mut scan.found,
                );
            }
        }
    }
    if !scan.calls.is_empty() {
        scan.bindings = unshadowed_bindings(&parsed.text.text, parsed.module(), &[]);
    }
    if !scan.classes.is_empty() || !scan.calls.is_empty() {
        scan.visit_body(&parsed.module().body);
    }
    scan.found
}
