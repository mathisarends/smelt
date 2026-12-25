//! Review TypedDict declarations in packages that import Pydantic, unless a keyword
//! contract requires the mapping.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name, typing_name,
    unshadowed_bindings,
};
use crate::checker::analysis::imports::ImportIndex;
use crate::checker::analysis::nodes::{parse_eval, walk_statements};
use crate::checker::analysis::records::TYPED_DICTS;
use crate::checker::files::SourceFile;
use crate::checker::patterns::is_within;
use crate::checker::rules::structure::keyword_contracts::keyed_types;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::collections::{BTreeSet, HashSet};

/// A TypedDict declared at the top level of a module.
struct Declaration<'a> {
    source: usize,
    name: &'a str,
    start: TextSize,
    kind: &'static str,
    /// Whether the module binds the name once, so that a contract can only mean this one.
    single: bool,
}

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let declared: Vec<Declaration<'_>> = context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(source, (_, parsed))| declarations(source, parsed))
        .collect();
    let declared = in_pydantic_packages(context, declared);
    if declared.is_empty() {
        return Vec::new();
    }
    // Consumers outside a package override still constrain its declarations.
    let definitions = context.definitions();
    let contracts: HashSet<String> = context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (file, parsed))| {
            let mut found = keyword_contracts(file, parsed);
            found.extend(keyed_types(definitions, module, parsed));
            // A TypedDict used as a base contributes keys to a combined mapping.
            for statement in &parsed.module().body {
                if let Stmt::ClassDef(class) = statement {
                    found.extend(
                        class
                            .bases()
                            .iter()
                            .filter_map(|base| definitions.attribute_path(module, base)),
                    );
                }
            }
            found
        })
        .collect();
    declared
        .into_iter()
        .filter(|item| {
            let module = &context.sources[item.source].0.module;
            !(item.single && contracts.contains(&format!("{module}.{}", item.name)))
        })
        .map(|item| finding(context, &item))
        .collect()
}

/// The declarations whose nearest package, subpackages included, imports Pydantic.
fn in_pydantic_packages<'a>(
    context: &StructureContext<'_>,
    declared: Vec<Declaration<'a>>,
) -> Vec<Declaration<'a>> {
    let packages: BTreeSet<&str> = declared
        .iter()
        .map(|item| nearest_package(context.sources[item.source].0))
        .collect();
    let candidates: Vec<_> = context
        .sources
        .iter()
        .copied()
        .filter(|(file, _)| {
            packages
                .iter()
                .any(|package| is_within(&file.module, package))
        })
        .collect();
    let importers = ImportIndex::external_importers(
        context.files,
        &context.project.root_packages,
        &candidates,
        "pydantic",
    );
    declared
        .into_iter()
        .filter(|item| {
            let package = nearest_package(context.sources[item.source].0);
            importers.iter().any(|module| is_within(module, package))
        })
        .collect()
}

/// The package that directly contains a module; a package contains its own `__init__.py`.
fn nearest_package(file: &SourceFile) -> &str {
    if file.is_package {
        return &file.module;
    }
    file.module
        .rsplit_once('.')
        .map_or(file.module.as_str(), |(package, _)| package)
}

fn keyword_contracts(file: &SourceFile, parsed: &ParsedSource) -> Vec<String> {
    let module = parsed.module();
    let mut annotations = walk_statements(module)
        .into_iter()
        .filter_map(|statement| {
            let parameter = statement
                .as_function_def_stmt()?
                .parameters
                .kwarg
                .as_ref()?;
            parameter.annotation.as_deref()
        })
        .peekable();
    if annotations.peek().is_none() {
        return Vec::new();
    }
    let counts = BindingCounts::new(module, Coverage::Full);
    if counts.get("*") != 0 {
        return Vec::new();
    }
    let mut bindings = direct_import_bindings(module, &file.module, file.is_package);
    bindings.retain(|name, _| counts.get(name) == 1);
    annotations
        .filter_map(|annotation| {
            let quoted;
            let annotation = if let Expr::StringLiteral(text) = annotation {
                quoted = parse_eval(text.value.to_str())?;
                quoted.expr()
            } else {
                annotation
            };
            let Expr::Subscript(item) = annotation else {
                return None;
            };
            if typing_name(&item.value, &bindings) != Some("Unpack") {
                return None;
            }
            let target = &*item.slice;
            if let Expr::Name(name) = target
                && !bindings.contains_key(name.id.as_str())
                && counts.get(name.id.as_str()) == 1
            {
                return Some(format!("{}.{}", file.module, name.id));
            }
            qualified_name(target, &bindings)
        })
        .collect()
}

fn declarations(source: usize, parsed: &ParsedSource) -> Vec<Declaration<'_>> {
    let module = parsed.module();
    let bindings = unshadowed_bindings(&parsed.text.text, module, &[]);
    let typed_dict = |expr: &Expr| {
        qualified_name(expr, &bindings).is_some_and(|name| TYPED_DICTS.contains(&name.as_str()))
    };
    let counts = std::cell::LazyCell::new(|| BindingCounts::new(module, Coverage::Full));
    let mut found = Vec::new();
    for statement in &module.body {
        let (name, start, kind) = match statement {
            Stmt::ClassDef(class) if class.bases().iter().any(typed_dict) => {
                (class.name.as_str(), class.name.start(), "class")
            }
            Stmt::Assign(node) => {
                let [Expr::Name(target)] = node.targets.as_slice() else {
                    continue;
                };
                let Expr::Call(call) = node.value.as_ref() else {
                    continue;
                };
                if !typed_dict(&call.func) {
                    continue;
                }
                (target.id.as_str(), target.start(), "functional")
            }
            _ => continue,
        };
        found.push(Declaration {
            source,
            name,
            start,
            kind,
            single: counts.get(name) == 1,
        });
    }
    found
}

fn finding(context: &StructureContext<'_>, item: &Declaration<'_>) -> StructureFinding {
    let (file, parsed) = context.sources[item.source];
    let name = item.name;
    let (line, column) = parsed.text.position(usize::from(item.start));
    StructureFinding {
        message: format!("{name} declares a TypedDict in a package that prefers Pydantic models"),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: json!({"name": name, "kind": item.kind}),
        hint: "Use the project's Pydantic model base when input needs validation. Preserve mapping contracts required by callers.".to_owned(),
        ..StructureFinding::default()
    }
}
