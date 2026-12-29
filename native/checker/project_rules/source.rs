//! Feed existing checker indexes into the plan engine once per source.
use super::engine::Fact;
use super::plan::{Plan, Query};
use super::words::{Subject, Words};
use crate::checker::Analysis;
use crate::checker::analysis::bindings::{FileBindings, qualified_name};
use crate::checker::analysis::edits::is_docstring;
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::token::TokenKind;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, InterpolatedStringElement, Stmt, StringLiteral};
use ruff_text_size::{Ranged, TextRange, TextSize};
use serde_json::json;
use std::collections::{BTreeMap, HashMap};

struct Target<'a> {
    input: RuleInput<'a>,
    plan: &'a Plan,
}

#[derive(Default)]
struct Scan<'a> {
    module: &'a str,
    layer: Option<&'a str>,
    comments: Vec<Target<'a>>,
    identifiers: Vec<Target<'a>>,
    strings: Vec<Target<'a>>,
    words: Words,
    docstring: Option<TextRange>,
    classes: Vec<Target<'a>>,
    calls: HashMap<&'a str, Vec<Target<'a>>>,
    bindings: Option<&'a HashMap<String, String>>,
    found: Vec<Violation>,
}

fn evaluate(
    targets: &[Target<'_>],
    fact: Fact<'_>,
    range: TextRange,
    layer: Option<&str>,
    found: &mut Vec<Violation>,
) {
    found.extend(
        targets
            .iter()
            .filter_map(|target| target.finding(&fact, range, layer)),
    );
}

impl Target<'_> {
    fn finding(&self, fact: &Fact<'_>, range: TextRange, layer: Option<&str>) -> Option<Violation> {
        let hit = self.plan.query.evaluate(fact)?;
        let range = match hit.span {
            Some(span) if span.end <= usize::from(range.len()) => TextRange::new(
                range.start() + TextSize::try_from(span.start).unwrap(),
                range.start() + TextSize::try_from(span.end).unwrap(),
            ),
            _ => range,
        };
        let (line, column) = self.input.place(range.start());
        let (end_line, end_column) = self.input.place(range.end());
        let mut expected = json!({(hit.evidence): hit.value});
        if let Query::ImportedCall(call) = &self.plan.query
            && !call.allowed.is_empty()
        {
            expected["allowed"] = json!(call.patterns());
        }
        let mut violation = self.input.violation(Finding {
            message: hit.message,
            line,
            column,
            end_line: Some(end_line),
            end_column: Some(end_column),
            expected,
            hint: self.plan.hint.clone(),
            fix: None,
        });
        violation.layer = layer.map(str::to_owned);
        Some(violation)
    }
}

impl Scan<'_> {
    fn skip_docstring(&mut self, body: &[Stmt]) {
        self.docstring = body
            .first()
            .filter(|stmt| is_docstring(stmt))
            .map(Ranged::range);
    }

    fn literal(&mut self, text: &str, range: TextRange) {
        let Some(target) = self.strings.first() else {
            return;
        };
        // Decoding an escape can shift every following offset. In that case
        // point at the literal instead of guessing where the word appeared.
        let range = if &target.input.parsed.text.text[range] == text {
            range
        } else {
            TextRange::empty(range.start())
        };
        evaluate(
            &self.strings,
            Fact::Words(self.words.split(text)),
            range,
            self.layer,
            &mut self.found,
        );
    }
}

impl<'ast> Visitor<'ast> for Scan<'_> {
    fn visit_stmt(&mut self, stmt: &'ast Stmt) {
        if !self.strings.is_empty() {
            if self.docstring == Some(stmt.range()) {
                return;
            }
            match stmt {
                Stmt::ClassDef(class) => self.skip_docstring(&class.body),
                Stmt::FunctionDef(function) => self.skip_docstring(&function.body),
                _ => {}
            }
        }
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
            && let Some(bindings) = self.bindings
            && let Some(name) = qualified_name(&call.func, bindings)
            && let Some(targets) = self.calls.get(name.as_str())
        {
            evaluate(
                targets,
                Fact::Call {
                    name: &name,
                    module: self.module,
                },
                expr.range(),
                self.layer,
                &mut self.found,
            );
        }
        visitor::walk_expr(self, expr);
    }

    fn visit_string_literal(&mut self, literal: &'ast StringLiteral) {
        self.literal(literal.as_str(), literal.content_range());
    }

    fn visit_interpolated_string_element(&mut self, element: &'ast InterpolatedStringElement) {
        if let InterpolatedStringElement::Literal(literal) = element {
            self.literal(&literal.value, literal.range());
        } else {
            visitor::walk_interpolated_string_element(self, element);
        }
    }
}

pub(in crate::checker) fn check(
    rules: &[(&CatalogRule, &Plan)],
    source: &SourceFile,
    parsed: &ParsedSource,
    layer: Option<&str>,
    files: &FileIndex,
    members: &BTreeMap<String, Vec<String>>,
    analysis: &Analysis<'_>,
) -> Vec<Violation> {
    let bindings = FileBindings::new(parsed);
    let mut modules = Vec::new();
    let mut scan = Scan {
        module: &source.module,
        layer,
        ..Scan::default()
    };
    for &(rule, plan) in rules {
        if !plan.scope.matches(&source.module, layer, members) {
            continue;
        }
        if !analysis.settings.enabled(
            rule,
            analysis.project.contracts,
            &source.module,
            &source.path,
            analysis.selected,
        ) {
            continue;
        };
        let project = analysis.project;
        let input = RuleInput {
            rule,
            source,
            parsed,
            bindings: &bindings,
            contracts: project.contracts,
            targets: project.targets,
        };
        let target = Target { input, plan };
        match &plan.query {
            Query::InstanceName { constructor, name } => {
                let mut hits = crate::checker::rules::selectors::instances::check(
                    &target.input,
                    std::slice::from_ref(constructor),
                    name,
                    false,
                    false,
                );
                for hit in &mut hits {
                    hit.hint = Some(plan.hint.clone());
                }
                scan.found.extend(hits);
            }
            Query::Packed(rule) => scan.found.extend(crate::checker::rules::selectors::check(
                &target.input,
                &rule.declaration.selector,
            )),
            Query::Class { .. } => scan.classes.push(target),
            Query::CommentWords(_) => scan.comments.push(target),
            Query::Words(Subject::Identifier, _) => scan.identifiers.push(target),
            Query::Words(Subject::String, _) => scan.strings.push(target),
            Query::Words(Subject::Module, _) => modules.push(target),
            Query::ImportedCall(call) => scan.calls.entry(&call.target).or_default().push(target),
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
            Query::PackageFiles(_) | Query::Import(_) => {}
        }
    }
    // All segments share the file's location. Report each rule once per path.
    for segment in source.module.split('.') {
        if modules.is_empty() {
            break;
        }
        let fact = Fact::Words(scan.words.split(segment));
        modules.retain(|target| {
            let Some(hit) = target.finding(&fact, TextRange::default(), layer) else {
                return true;
            };
            scan.found.push(hit);
            false
        });
    }
    if !scan.comments.is_empty() || !scan.identifiers.is_empty() {
        for token in parsed.parsed.tokens() {
            if token.kind() == TokenKind::Identifier && !scan.identifiers.is_empty() {
                let text = &parsed.text.text[token.range()];
                evaluate(
                    &scan.identifiers,
                    Fact::Words(scan.words.split(text)),
                    token.range(),
                    layer,
                    &mut scan.found,
                );
            } else if token.kind() == TokenKind::Comment && !scan.comments.is_empty() {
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
        scan.bindings = Some(bindings.imports());
    }
    if !scan.strings.is_empty() {
        scan.skip_docstring(&parsed.module().body);
    }
    if !scan.classes.is_empty() || !scan.calls.is_empty() || !scan.strings.is_empty() {
        scan.visit_body(&parsed.module().body);
    }
    scan.found
}
