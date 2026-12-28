//! Static project policy. Frontends produce plans. The engine consumes source facts.
mod coverage;
mod engine;
mod plan;
mod python;
mod source;
mod words;

pub(super) use coverage::scope_findings;
pub(super) use engine::ImportFact;
pub use plan::{Plan, Query};
pub(super) use source::check;

use super::settings::CatalogRule;
use serde::Deserialize;
use serde_json::{Value, json};

impl From<&Plan> for CatalogRule {
    fn from(plan: &Plan) -> Self {
        Self {
            code: plan.code.clone(),
            name: plan.code.clone(),
            category: "project".into(),
            enabled_by_default: false,
            scope: "source".into(),
            requires: if matches!(plan.query, Query::Import(_)) {
                vec!["syntax".into(), "imports".into()]
            } else {
                vec!["syntax".into()]
            },
            summary: plan.summary(),
            instruction: plan.hint.clone(),
            before_edit: true,
        }
    }
}

#[derive(Deserialize)]
struct Request {
    files: Vec<(String, String)>,
    layers: Vec<String>,
    members: Vec<String>,
}

pub fn compile(
    files: &[(String, String)],
    layers: &[String],
    members: &[String],
) -> Result<Vec<Plan>, String> {
    let plans = python::compile(files)?;
    for plan in &plans {
        if let Some(member) = &plan.scope.member
            && !members.contains(member)
        {
            return Err(format!("{}: unknown workspace member {member}", plan.code));
        }
        let target = match &plan.query {
            Query::Import(query) => query.layer.as_ref(),
            _ => None,
        };
        for layer in plan.scope.layer.iter().chain(target) {
            if !layers.contains(layer) {
                return Err(format!("{}: unknown architecture layer {layer}", plan.code));
            }
        }
    }
    Ok(plans)
}

/// Only catalog metadata crosses the Python CLI boundary.
pub fn metadata() -> Result<Value, String> {
    let request: Request =
        serde_json::from_reader(std::io::stdin().lock()).map_err(|error| error.to_string())?;
    let plans = compile(&request.files, &request.layers, &request.members)?;
    let rules: Vec<_> = plans.iter().map(|plan| json!({
        "imports": matches!(plan.query, Query::Import(_)),
        "code": plan.code, "summary": plan.summary(), "hint": plan.hint, "layer": plan.scope.layer,
    })).collect();
    Ok(json!({"rules": rules}))
}
