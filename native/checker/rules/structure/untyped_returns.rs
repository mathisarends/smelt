//! typing/untyped-dict-return: functions whose declared result is a dictionary of `Any`.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::definitions::Spelling;
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::analysis::unparse::unparse;
use crate::checker::rules::dict_returns::WIRE_METHODS;
use crate::checker::rules::tuples::dictated;
use rayon::prelude::*;
use ruff_python_ast::Stmt;
use ruff_text_size::Ranged;
use serde_json::json;

const HINT: &str = "Return a dataclass, a Pydantic model or a TypedDict that names the fields. \
    Where a package owns a wire format, turn the rule off in its override.";

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let per_file: Vec<Vec<StructureFinding>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (file, parsed))| {
            let mut found = Vec::new();
            for statement in walk_statements(parsed.module()) {
                let Stmt::FunctionDef(function) = statement else {
                    continue;
                };
                let Some(returns) = function.returns.as_deref() else {
                    continue;
                };
                let name = function.name.as_str();
                if dictated(function) || WIRE_METHODS.contains(&name) {
                    continue;
                }
                let Some(spelling) = definitions.untyped_mapping(module, returns) else {
                    continue;
                };
                let annotation = unparse(&parsed.text.text, returns);
                let reason = match spelling {
                    Spelling::Direct => "which names no fields",
                    Spelling::Alias => "an alias of a dictionary that names no fields",
                };
                let (line, column) = parsed.text.position(usize::from(returns.start()));
                found.push(StructureFinding {
                    message: format!("{name} returns {annotation}, {reason}"),
                    path: file.path.clone(),
                    position: Some((line, column + 1)),
                    source_module: Some(file.module.clone()),
                    expected: json!({
                        "function": name,
                        "returns": annotation,
                        "alias": spelling == Spelling::Alias,
                        "automatic_rewrite": false,
                    }),
                    hint: HINT.to_owned(),
                    ..StructureFinding::default()
                });
            }
            found
        })
        .collect();
    per_file.into_iter().flatten().collect()
}
