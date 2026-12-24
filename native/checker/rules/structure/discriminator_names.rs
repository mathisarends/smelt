//! modeling/discriminator-name-convention: a project-selected Python field name for the
//! discriminator of a union, independent of serialized aliases.
use super::{StructureContext, StructureFinding, last_segment};
use crate::checker::analysis::discriminated_unions::{
    DiscriminatedUnion, discriminated_unions, own_field,
};
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::BTreeSet;

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let unions = discriminated_unions(context.definitions(), context.sources);
    let reported: Vec<Reported<'_>> = unions
        .iter()
        .filter_map(|union| {
            let file = context.sources[union.module].0;
            let preferred = context
                .contracts
                .policy_for(&file.module, "discriminator_name")?
                .value
                .as_str()?;
            (union.field != preferred).then(|| Reported {
                union,
                preferred,
                classes: union
                    .members
                    .iter()
                    .map(|member| member.name.as_str())
                    .collect(),
            })
        })
        .collect();
    reported
        .iter()
        .enumerate()
        .filter(|(index, item)| !is_covered(&reported, *index, item))
        .map(|(_, item)| finding(context, item.union, item.preferred))
        .collect()
}

/// A union with a field name the policy of its module does not allow.
struct Reported<'a> {
    union: &'a DiscriminatedUnion<'a>,
    preferred: &'a str,
    classes: BTreeSet<&'a str>,
}

/// Whether another finding already names the field of this alias: a declared union or a
/// larger alias with the same members, or an earlier alias of exactly these members.
fn is_covered(reported: &[Reported<'_>], index: usize, item: &Reported<'_>) -> bool {
    item.union.declared.is_none()
        && reported.iter().enumerate().any(|(other_index, other)| {
            other_index != index
                && other.union.complete
                && other.union.field == item.union.field
                && item.classes.is_subset(&other.classes)
                && (other.union.declared.is_some()
                    || other.classes.len() > item.classes.len()
                    || other_index < index)
        })
}

fn finding(
    context: &StructureContext<'_>,
    union: &DiscriminatedUnion<'_>,
    preferred: &str,
) -> StructureFinding {
    let (file, parsed) = context.sources[union.module];
    let actual = union.field;
    let (line, column) = parsed.text.position(usize::from(union.range.start()));
    let shared = StructureFinding {
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        ..StructureFinding::default()
    };
    if union.declared.is_some() {
        return StructureFinding {
            message: format!(
                "Pydantic union uses discriminator {actual:?} instead of {preferred:?}"
            ),
            expected: json!({"actual": actual, "discriminator_name": preferred}),
            hint: format!(
                "Rename the tag field on each variant to {preferred} and update the discriminator. \
                 Check aliases and external schemas first."
            ),
            ..shared
        };
    }
    let alias = union.alias.unwrap_or_default();
    let names: Vec<&str> = union
        .members
        .iter()
        .map(|member| last_segment(&member.name))
        .collect();
    let members: Vec<Value> = union
        .members
        .iter()
        .map(|member| {
            let (source, text) = context.sources[member.module];
            let line = own_field(member.class, actual)
                .map(|field| text.text.position(usize::from(field.start())).0);
            json!({"class": last_segment(&member.name), "path": source.path, "line": line})
        })
        .collect();
    let (end_line, end_column) = parsed.text.position(usize::from(union.range.end()));
    StructureFinding {
        message: format!(
            "union {alias} tells its members apart by {actual:?} instead of {preferred:?}"
        ),
        end_line: Some(end_line),
        end_column: Some(end_column + 1),
        expected: json!({
            "actual": actual,
            "discriminator_name": preferred,
            "union": alias,
            "members": members,
        }),
        hint: format!(
            "Rename {actual} to {preferred} in every member: {}. Update the code that reads \
             or passes the field. Check stored data and external schemas first.",
            names.join(", ")
        ),
        ..shared
    }
}
