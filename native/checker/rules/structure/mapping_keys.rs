//! typing/prefer-named-mapping-key: mappings of one project class that several modules key by `str`.
use super::{StructureContext, StructureFinding, last_segment};
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::analysis::unparse::unparse;
use crate::checker::files::SourceFile;
use rayon::prelude::*;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

/// Two modules are often one producer and its only consumer.
const MIN_MODULES: usize = 3;
const HINT: &str = "If the mappings share one key, reuse or declare a type alias of str that names \
    it and use it in each of them. Give indexes by different keys, such as by ID and by name, \
    separate aliases.";

/// One annotation that declares a mapping with `str` keys.
struct Site<'a> {
    source: &'a SourceFile,
    line: usize,
    column: usize,
    annotation: String,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let scanned: Vec<Vec<(String, Site<'_>)>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (source, parsed))| {
            let mut found = Vec::new();
            for declared in walk_statements(parsed.module())
                .into_iter()
                .flat_map(contracts)
            {
                for value in definitions.string_keyed_classes(module, declared) {
                    let (line, column) = parsed.text.position(usize::from(declared.start()));
                    let site = Site {
                        source,
                        line,
                        column: column + 1,
                        annotation: unparse(&parsed.text.text, declared),
                    };
                    found.push((value, site));
                }
            }
            found
        })
        .collect();
    let mut groups: BTreeMap<(&str, String), Vec<Site<'_>>> = BTreeMap::new();
    for (value, site) in scanned.into_iter().flatten() {
        let package = site.source.module.split('.').next().unwrap_or_default();
        groups.entry((package, value)).or_default().push(site);
    }
    groups
        .into_iter()
        .filter_map(|((_, value), sites)| report(&value, sites))
        .collect()
}

/// The annotations through which a statement passes values to other code: the parameters and
/// the result of a function, and the attributes a class declares.
fn contracts(statement: &Stmt) -> Vec<&Expr> {
    match statement {
        Stmt::FunctionDef(function) => function
            .parameters
            .iter_non_variadic_params()
            .filter_map(|parameter| parameter.annotation())
            .chain(function.returns.as_deref())
            .collect(),
        Stmt::ClassDef(class) => class
            .body
            .iter()
            .filter_map(|member| match member {
                Stmt::AnnAssign(field) if field.target.is_name_expr() => {
                    Some(field.annotation.as_ref())
                }
                _ => None,
            })
            .collect(),
        _ => Vec::new(),
    }
}

/// One finding for all `sites`, at the first of them.
fn report(value: &str, mut sites: Vec<Site<'_>>) -> Option<StructureFinding> {
    let modules: BTreeSet<&str> = sites
        .iter()
        .map(|site| site.source.module.as_str())
        .collect();
    if modules.len() < MIN_MODULES {
        return None;
    }
    let modules = modules.len();
    sites.sort_by(|left, right| {
        (&left.source.path, left.line, left.column).cmp(&(
            &right.source.path,
            right.line,
            right.column,
        ))
    });
    let locations: Vec<Value> = sites
        .iter()
        .map(|site| {
            json!({
                "path": site.source.path,
                "line": site.line,
                "column": site.column,
                "annotation": site.annotation,
            })
        })
        .collect();
    let first = &sites[0];
    Some(StructureFinding {
        message: format!(
            "{} mappings of {} use str keys across {modules} modules",
            sites.len(),
            last_segment(value),
        ),
        path: first.source.path.clone(),
        position: Some((first.line, first.column)),
        source_module: Some(first.source.module.clone()),
        expected: json!({
            "value": value,
            "module_count": modules,
            "locations": locations,
            "automatic_rewrite": false,
        }),
        hint: HINT.to_owned(),
        ..StructureFinding::default()
    })
}
