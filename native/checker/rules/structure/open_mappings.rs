//! Diagnostics shared by the two untyped dictionary rules.
use super::{CatalogRule, StructureContext, StructureFinding, Violation, violation};
use crate::checker::analysis::definitions::open_mappings::Problem;
use crate::checker::analysis::definitions::{MappingValue, UntypedMapping};
use serde_json::json;

impl UntypedMapping {
    pub(super) fn reason(&self) -> &'static str {
        if self.alias {
            "an alias of a dictionary that names no fields"
        } else {
            "which names no fields"
        }
    }

    pub(super) fn hint(&self) -> String {
        let problem = match self.value {
            MappingValue::Object => "object requires narrowing values but leaves keys unchecked.",
            MappingValue::Any => "Any leaves both key names and operations on values unchecked.",
        };
        format!(
            "{problem} Name fixed fields in a dataclass, a Pydantic model or a TypedDict. \
             For JSON use dict[str, JsonValue]. For arbitrary external values put \
             `# smelt: open-mapping -- <reason>` directly above an explicit mapping type alias."
        )
    }
}

/// Report each declaration once, under a typing rule enabled for its defining module.
pub(super) fn declarations<'r>(
    rules: &[&'r CatalogRule],
    context: &StructureContext<'_>,
    enabled: impl Fn(&'r CatalogRule, &str, &str) -> bool,
) -> Vec<Violation> {
    let rules: Vec<_> = rules
        .iter()
        .copied()
        .filter(|rule| {
            matches!(
                rule.code.as_str(),
                "typing/untyped-dict-field" | "typing/untyped-dict-return"
            )
        })
        .collect();
    if rules.is_empty() {
        return Vec::new();
    }
    let mut found = Vec::new();
    for issue in &context.definitions().open_mappings.issues {
        let (file, parsed) = context.sources[issue.module];
        let Some(rule) = rules
            .iter()
            .find(|rule| enabled(rule, &file.module, &file.path))
        else {
            continue;
        };
        let (message, hint) = match issue.problem {
            Problem::MissingAlias => (
                "open-mapping has no explicit mapping alias directly below it",
                "Place the directive on its own line immediately above a module-level type statement or TypeAlias declaration.",
            ),
            Problem::MissingReason => (
                "open-mapping requires a reason",
                "Write `# smelt: open-mapping -- <reason>` and explain who determines the keys.",
            ),
            Problem::Redundant => (
                "redundant open-mapping on an alias that does not directly declare an open mapping",
                "Remove the directive. Only mark the original mapping with Any or object values.",
            ),
        };
        let (line, column) = parsed.text.position(issue.offset);
        let finding = StructureFinding {
            path: file.path.clone(),
            source_module: Some(file.module.clone()),
            position: Some((line, column + 1)),
            message: message.to_owned(),
            hint: hint.to_owned(),
            expected: json!({"directive": "open-mapping", "automatic_rewrite": false}),
            ..StructureFinding::default()
        };
        found.push(violation(rule, finding));
    }
    found
}
