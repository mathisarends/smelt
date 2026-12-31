//! String tags in resolved discriminated unions.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::typing_bindings;
use crate::checker::analysis::discriminated_unions::{own_field, string_tag};
use crate::checker::analysis::repr::str_repr;
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let mut found = Vec::new();
    let mut seen = HashSet::new();
    let mut bindings = HashMap::new();
    for union in context.discriminated_unions() {
        if !union.complete || union.members.len() < 2 {
            continue;
        }
        let field = union.field;
        for member in &union.members {
            if !seen.insert((&member.name, field)) {
                continue;
            }
            let (file, parsed) = context.sources[member.module];
            let target = context.targets.for_path(&file.absolute);
            if target.below(3, 11) {
                continue;
            }
            let Some(node) = own_field(member.class, field) else {
                continue;
            };
            let names = bindings
                .entry(member.module)
                .or_insert_with(|| typing_bindings(parsed.module()));
            let Some(value) = string_tag(
                context.definitions(),
                member.module,
                &node.annotation,
                names,
            ) else {
                continue;
            };
            let class = member.class.name.as_str();
            let (line, column) = parsed.text.position(usize::from(node.start()));
            let (end_line, end_column) = parsed.text.position(usize::from(node.end()));
            found.push(StructureFinding {
                message: format!(
                    "consider a StrEnum member for {class}.{field}'s discriminator {}",
                    str_repr(&value)
                ),
                path: file.path.clone(),
                source_module: Some(file.module.clone()),
                position: Some((line, column + 1)),
                end_line: Some(end_line),
                end_column: Some(end_column + 1),
                expected: json!({
                    "class": class,
                    "field": field,
                    "value": value,
                    "python": target.to_json(),
                    "automatic_rewrite": false,
                }),
                hint: "Use Literal[EnumType.MEMBER] with a shared StrEnum and the same member in the default. Preserve the wire string. If variants belong to different features and each owns one value, keep the literal with a reasoned suppression.".to_owned(),
                ..StructureFinding::default()
            });
        }
    }
    found
}
