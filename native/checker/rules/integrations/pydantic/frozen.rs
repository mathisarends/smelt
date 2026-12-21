//! Shallow freezing still permits mutation of a collection stored in a model field.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, annotation_name, qualified_name, unshadowed_bindings,
};
use crate::checker::analysis::nodes::assigned_call;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashMap;

fn frozen(
    class: &StmtClassDef,
    bindings: &HashMap<String, String>,
    models: &HashMap<&str, bool>,
) -> Option<bool> {
    let [base] = class.bases() else { return None };
    if !class.keywords().is_empty() || !class.decorator_list.is_empty() {
        return None;
    }
    let inherited = match qualified_name(base, bindings).as_deref() {
        Some("pydantic.BaseModel" | "pydantic.main.BaseModel") => false,
        _ => *models.get(base.as_name_expr()?.id.as_str())?,
    };
    let counts = BindingCounts::direct_of_statements(&class.body);
    match counts.get("model_config") {
        0 => return Some(inherited),
        1 => (),
        _ => return None,
    }
    let (_, call) = class
        .body
        .iter()
        .filter_map(assigned_call)
        .find(|(name, _)| *name == "model_config")?;
    if !matches!(
        qualified_name(&call.func, bindings).as_deref(),
        Some("pydantic.ConfigDict" | "pydantic.config.ConfigDict")
    ) || !call.arguments.args.is_empty()
    {
        return None;
    }
    let mut result = inherited;
    for kw in &call.arguments.keywords {
        if kw.arg.as_ref()?.as_str() == "frozen" {
            let Expr::BooleanLiteral(value) = &kw.value else {
                return None;
            };
            result = value.value;
        }
    }
    Some(result)
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let bindings = unshadowed_bindings(&input.parsed.text.text, module, &["list", "dict", "set"]);
    let counts = BindingCounts::new(module, Coverage::Full);
    let mut models = HashMap::new();
    let mut found = Vec::new();
    for statement in &module.body {
        let Stmt::ClassDef(class) = statement else {
            continue;
        };
        let Some(state) = frozen(class, &bindings, &models) else {
            continue;
        };
        if counts.get(class.name.as_str()) == 1 {
            models.insert(class.name.as_str(), state);
        }
        if !state {
            continue;
        }
        for item in &class.body {
            let Stmt::AnnAssign(field) = item else {
                continue;
            };
            let Expr::Name(name) = field.target.as_ref() else {
                continue;
            };
            if name.id.starts_with('_') || name.id == "model_config" {
                continue;
            }
            let Some(kind) = annotation_name(&field.annotation, &bindings) else {
                continue;
            };
            let Some(alternative) = crate::checker::rules::frozen_collections::alternative(&kind)
            else {
                continue;
            };
            let (line, column) = input.place(field.start());
            found.push(input.violation(Finding{
                message:format!("Frozen model {}.{} contains mutable {} contents",class.name,name.id,kind.trim_start_matches("builtins.")),
                line,column,end_line:None,end_column:None,
                expected:json!({"class":class.name.as_str(),"field":name.id.as_str(),"mutable_type":kind}),
                hint:format!("Review ownership and serialization. Consider {alternative}."),
                fix:None,
            }));
        }
    }
    found
}
