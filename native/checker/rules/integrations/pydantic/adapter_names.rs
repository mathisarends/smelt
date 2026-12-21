//! Distinguish module-level Pydantic TypeAdapters from the values they validate.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name,
};
use crate::checker::analysis::nodes::{assigned_call, is_upper};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::Expr;
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    if !input.parsed.text.text.contains("TypeAdapter") {
        return Vec::new();
    }
    let module = input.parsed.module();
    let counts = BindingCounts::new(module, Coverage::Full);
    if counts.get("*") > 0 {
        return Vec::new();
    }
    let mut imports = direct_import_bindings(module, &input.source.module, input.source.is_package);
    imports.retain(|name, _| counts.get(name) == 1);
    let mut findings = Vec::new();
    for statement in &module.body {
        let Some((name, call)) = assigned_call(statement) else {
            continue;
        };
        let constructor = match call.func.as_ref() {
            Expr::Subscript(item) => item.value.as_ref(),
            other => other,
        };
        if !matches!(
            qualified_name(constructor, &imports).as_deref(),
            Some("pydantic.TypeAdapter" | "pydantic.type_adapter.TypeAdapter")
        ) || counts.get(name) != 1
            || name.trim_matches('_').is_empty()
            || matches!(name.rsplit('_').next(), Some("adapter" | "ADAPTER"))
        {
            continue;
        }
        let suffix = if is_upper(name) {
            "_ADAPTER"
        } else {
            "_adapter"
        };
        let candidate = format!("{}{suffix}", name.trim_end_matches('_'));
        let suggested = (counts.get(&candidate) == 0).then_some(candidate);
        let rename = match &suggested {
            Some(new) => format!("Rename {name} to {new}"),
            None => format!("Rename {name} to an unused name ending in {suffix}"),
        };
        let (line, column) = input.place(statement.start());
        findings.push(input.violation(Finding {
            message: format!("module-level TypeAdapter {name} lacks the {suffix} suffix"),
            line,
            column,
            end_line: None,
            end_column: None,
            expected: json!({
                "name": name,
                "suggested_name": suggested,
                "automatic_rename": false,
            }),
            hint: format!("{rename} and update references, imports and exports."),
            fix: None,
        }));
    }
    findings
}
