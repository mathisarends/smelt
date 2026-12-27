//! typing/untyped-dict-field: record fields declared as a dictionary of `Any`.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::definitions::{Definitions, UntypedMapping};
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::analysis::records::{RecordKind, record_kind};
use crate::checker::analysis::unparse::unparse;
use rayon::prelude::*;
use ruff_python_ast::{Expr, Stmt, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;

/// Annotations of attributes that are no fields of an instance.
const NO_FIELDS: [&str; 3] = [
    "typing.ClassVar",
    "typing_extensions.ClassVar",
    "dataclasses.InitVar",
];

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let per_file: Vec<Vec<StructureFinding>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (file, parsed))| {
            let mut found = Vec::new();
            for statement in walk_statements(parsed.module()) {
                let Stmt::ClassDef(class) = statement else {
                    continue;
                };
                for (field, declared, mapping) in untyped_fields(definitions, module, class) {
                    let owner = class.name.as_str();
                    let annotation = unparse(&parsed.text.text, declared);
                    let reason = mapping.reason();
                    let (line, column) = parsed.text.position(usize::from(declared.start()));
                    found.push(StructureFinding {
                        message: format!("{owner}.{field} holds {annotation}, {reason}"),
                        path: file.path.clone(),
                        position: Some((line, column + 1)),
                        source_module: Some(file.module.clone()),
                        expected: json!({
                            "class": owner,
                            "field": field,
                            "annotation": annotation,
                            "alias": mapping.alias,
                            "automatic_rewrite": false,
                        }),
                        hint: mapping.hint(),
                        ..StructureFinding::default()
                    });
                }
            }
            found
        })
        .collect();
    per_file.into_iter().flatten().collect()
}

/// The fields a record class declares as an untyped dictionary, with their annotations.
fn untyped_fields<'a>(
    definitions: &Definitions<'_>,
    module: usize,
    class: &'a StmtClassDef,
) -> Vec<(&'a str, &'a Expr, UntypedMapping)> {
    let mut kind = None;
    let mut found = Vec::new();
    for statement in &class.body {
        let Stmt::AnnAssign(node) = statement else {
            continue;
        };
        let Some(name) = node.target.as_name_expr().map(|name| name.id.as_str()) else {
            continue;
        };
        // A library dictates names such as __pydantic_extra__.
        if (name.starts_with("__") && name.ends_with("__"))
            || definitions.is_one_of(module, &node.annotation, &NO_FIELDS)
        {
            continue;
        }
        let Some(mapping) = definitions.untyped_mapping(module, &node.annotation) else {
            continue;
        };
        // Resolving the bases costs more than reading an annotation, so it comes last.
        let Some(record) = *kind.get_or_insert_with(|| record_kind(definitions, module, class))
        else {
            return Vec::new();
        };
        if record == RecordKind::Model && name.starts_with('_') {
            continue;
        }
        found.push((name, node.annotation.as_ref(), mapping));
    }
    found
}
