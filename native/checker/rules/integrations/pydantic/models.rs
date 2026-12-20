//! Review TypedDict declarations unless a keyword parameter requires the mapping.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name, typing_name,
    unshadowed_bindings,
};
use crate::checker::analysis::nodes::{parse_eval, walk_statements};
use crate::checker::analysis::records::TYPED_DICTS;
use crate::checker::files::SourceFile;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashSet;

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    // Consumers outside a package override still constrain its declarations.
    let contracts: HashSet<String> = context
        .sources
        .par_iter()
        .flat_map_iter(|(file, parsed)| keyword_contracts(file, parsed))
        .collect();
    context
        .sources
        .par_iter()
        .flat_map_iter(|(file, parsed)| declarations(file, parsed, &contracts))
        .collect()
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

fn declarations(
    file: &SourceFile,
    parsed: &ParsedSource,
    contracts: &HashSet<String>,
) -> Vec<StructureFinding> {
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
        if contracts.contains(&format!("{}.{name}", file.module)) && counts.get(name) == 1 {
            continue;
        }
        let (line, column) = parsed.text.position(usize::from(start));
        found.push(StructureFinding {
            message: format!("{name} declares a TypedDict in a package that prefers Pydantic models"),
            path: file.path.clone(),
            position: Some((line, column + 1)),
            source_module: Some(file.module.clone()),
            expected: json!({"name": name, "kind": kind}),
            hint: "Use the project's Pydantic model base when input needs validation. Preserve mapping contracts required by callers.".to_owned(),
            ..StructureFinding::default()
        });
    }
    found
}
