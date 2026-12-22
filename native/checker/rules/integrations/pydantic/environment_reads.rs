//! pydantic/prefer-settings: single variables read past the settings classes.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, import_bindings, qualified_name,
};
use crate::checker::analysis::imports::ImportIndex;
use crate::checker::files::SourceFile;
use crate::checker::patterns::is_within;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprContext};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::collections::HashMap;

/// One variable taken from the process environment.
struct Read<'a> {
    start: TextSize,
    /// The expression that reads, such as `os.getenv`.
    form: &'static str,
    /// The name of the variable, or the expression that computes it.
    variable: &'a str,
}

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let read: Vec<(&SourceFile, &ParsedSource, Vec<Read<'_>>)> = context
        .sources
        .par_iter()
        .map(|(file, parsed)| (*file, *parsed, reads(file, parsed)))
        .filter(|(_, _, found)| !found.is_empty())
        .collect();
    if read.is_empty() {
        return Vec::new();
    }
    let importers = ImportIndex::external_importers(
        context.files,
        &context.project.root_packages,
        context.sources,
        "pydantic_settings",
    );
    // Settings classes and the code that needs them often live in sibling packages, so
    // the root package decides, not the package that directly contains the read.
    let uses_settings = |file: &SourceFile| {
        let roots = &context.project.root_packages;
        roots
            .iter()
            .filter(|root| is_within(&file.module, root))
            .any(|root| importers.iter().any(|module| is_within(module, root)))
    };
    read.iter()
        .filter(|(file, _, _)| uses_settings(file))
        .flat_map(|(file, parsed, found)| found.iter().map(|read| finding(file, parsed, read)))
        .collect()
}

fn reads<'a>(file: &SourceFile, parsed: &'a ParsedSource) -> Vec<Read<'a>> {
    let text = &parsed.text.text;
    if !text.contains("environ") && !text.contains("getenv") {
        return Vec::new();
    }
    let module = parsed.module();
    // Writing `os.environ["A"]` leaves the name `os` bound to the import.
    let counts = BindingCounts::new(module, Coverage::Direct);
    if counts.get("*") > 0 {
        return Vec::new();
    }
    let mut bindings = import_bindings(module, &file.module, file.is_package);
    bindings.retain(|name, _| counts.get(name) == 1);
    let mut collector = Collector {
        text,
        bindings,
        found: Vec::new(),
    };
    collector.visit_body(&module.body);
    collector.found
}

struct Collector<'a> {
    text: &'a str,
    bindings: HashMap<&'a str, String>,
    found: Vec<Read<'a>>,
}

impl<'a> Visitor<'a> for Collector<'a> {
    fn visit_expr(&mut self, expression: &'a Expr) {
        let read = match expression {
            Expr::Call(call) => match qualified_name(&call.func, &self.bindings).as_deref() {
                Some("os.getenv") => Some("os.getenv"),
                Some("os.environ.get") => Some("os.environ.get"),
                _ => None,
            }
            .zip(call.arguments.find_argument_value("key", 0)),
            Expr::Subscript(item) if item.ctx == ExprContext::Load => {
                (qualified_name(&item.value, &self.bindings).as_deref() == Some("os.environ"))
                    .then_some(("os.environ[...]", item.slice.as_ref()))
            }
            _ => None,
        };
        if let Some((form, key)) = read {
            self.found.push(Read {
                start: expression.start(),
                form,
                variable: match key {
                    Expr::StringLiteral(name) => name.value.to_str(),
                    computed => &self.text[computed.range()],
                },
            });
        }
        visitor::walk_expr(self, expression);
    }
}

fn finding(file: &SourceFile, parsed: &ParsedSource, read: &Read<'_>) -> StructureFinding {
    let (line, column) = parsed.text.position(usize::from(read.start));
    StructureFinding {
        message: format!(
            "{} reads {} in a package that uses pydantic-settings",
            read.form, read.variable
        ),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: json!({"variable": read.variable, "form": read.form}),
        hint: "Declare the variable as a field of a settings class and pass the value in. Ignore a variable that the platform or another tool defines, with that reason.".to_owned(),
        ..StructureFinding::default()
    }
}
