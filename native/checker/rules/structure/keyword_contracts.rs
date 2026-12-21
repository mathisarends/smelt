//! typing/implicit-keyword-contract: definitions that accept any keyword and calls that hide
//! which of the declared keywords they pass.
mod callees;
mod options;

pub(in crate::checker::rules) use callees::keyed_types;

use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{annotation_name, qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::{is_constant, walk_statements};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Keyword, Stmt};
use ruff_text_size::{Ranged, TextSize};
use serde_json::{Value, json};
use std::collections::HashSet;

/// A finding of one file before its offset becomes a line.
struct Reported {
    start: TextSize,
    message: String,
    expected: Value,
    hint: String,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let per_file: Vec<Vec<StructureFinding>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (file, parsed))| {
            let mut reported = open_parameters(parsed);
            let single_use = options::single_use(parsed);
            // The single-use dictionary names its keys, so its finding says more.
            let known: HashSet<TextSize> = single_use.iter().map(|item| item.start).collect();
            reported.extend(single_use);
            reported.extend(
                callees::hidden_keywords(definitions, module, parsed)
                    .into_iter()
                    .filter(|item| !known.contains(&item.start)),
            );
            reported
                .into_iter()
                .map(|item| finding(file, parsed, item))
                .collect()
        })
        .collect();
    per_file.into_iter().flatten().collect()
}

fn finding(file: &SourceFile, parsed: &ParsedSource, reported: Reported) -> StructureFinding {
    let (line, column) = parsed.text.position(usize::from(reported.start));
    StructureFinding {
        message: reported.message,
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: reported.expected,
        hint: reported.hint,
        ..StructureFinding::default()
    }
}

/// Functions whose ** parameter accepts anything and whose body reads it.
fn open_parameters(parsed: &ParsedSource) -> Vec<Reported> {
    let module = parsed.module();
    let bindings = unshadowed_bindings(
        &parsed.text.text,
        module,
        &["object", "classmethod", "staticmethod"],
    );
    let mut found = Vec::new();
    for statement in walk_statements(module) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        let Some(parameter) = &function.parameters.kwarg else {
            continue;
        };
        let name = function.name.as_str();
        if (name.starts_with("__") && name.ends_with("__"))
            || function.decorator_list.iter().any(|decorator| {
                !matches!(
                    qualified_name(&decorator.expression, &bindings).as_deref(),
                    Some("builtins.classmethod" | "builtins.staticmethod")
                )
            })
            || function.body.iter().all(|stmt| match stmt {
                Stmt::Pass(_) | Stmt::Raise(_) => true,
                Stmt::Expr(node) => is_constant(&node.value),
                _ => false,
            })
        {
            continue;
        }
        let kind = match parameter.annotation.as_deref() {
            None => "unannotated",
            Some(annotation) => match annotation_name(annotation, &bindings).as_deref() {
                Some("typing.Any" | "typing_extensions.Any") => "Any",
                Some("builtins.object") => "object",
                _ => continue,
            },
        };
        let param = parameter.name.as_str();
        let mut usage = Usage {
            name: param,
            forwarded: false,
            other: false,
        };
        usage.visit_body(&function.body);
        if usage.forwarded && !usage.other {
            continue;
        }
        found.push(Reported {
            start: parameter.name.start(),
            message: format!("{name} accepts arbitrary keys and values through **{param}"),
            expected: json!({"function": name, "parameter": param, "kind": kind}),
            hint: "Declare keyword-only parameters or accept a named options model. Use Unpack[Options] for a fixed keyword interface.".to_owned(),
        });
    }
    found
}

struct Usage<'a> {
    name: &'a str,
    forwarded: bool,
    other: bool,
}

impl<'a> Visitor<'a> for Usage<'_> {
    fn visit_keyword(&mut self, keyword: &'a Keyword) {
        if keyword.arg.is_none()
            && matches!(&keyword.value, Expr::Name(name) if name.id == self.name)
        {
            self.forwarded = true;
        } else {
            visitor::walk_keyword(self, keyword);
        }
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        if matches!(expr, Expr::Name(name) if name.id == self.name) {
            self.other = true;
        }
        visitor::walk_expr(self, expr);
    }

    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        if !matches!(stmt, Stmt::FunctionDef(_) | Stmt::ClassDef(_)) {
            visitor::walk_stmt(self, stmt);
        }
    }
}
