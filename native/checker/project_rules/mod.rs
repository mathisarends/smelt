//! Static project policy. Frontends produce plans. The engine consumes source facts.
mod engine;
mod plan;
mod python;
mod source;

pub use plan::Plan;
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
            default_severity: "warning".into(),
            enabled_by_default: false,
            scope: "source".into(),
            requires: vec!["syntax".into()],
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
}

pub fn compile(files: &[(String, String)], layers: &[String]) -> Result<Vec<Plan>, String> {
    let plans = python::compile(files)?;
    for plan in &plans {
        if let Some(layer) = &plan.layer
            && !layers.contains(layer)
        {
            return Err(format!("{}: unknown architecture layer {layer}", plan.code));
        }
    }
    Ok(plans)
}

/// Only catalog metadata crosses the Python CLI boundary.
pub fn metadata() -> Result<Value, String> {
    let request: Request =
        serde_json::from_reader(std::io::stdin().lock()).map_err(|error| error.to_string())?;
    let plans = compile(&request.files, &request.layers)?;
    let rules: Vec<_> = plans.iter().map(|plan| json!({
        "code": plan.code, "summary": plan.summary(), "hint": plan.hint, "layer": plan.layer,
    })).collect();
    Ok(json!({"rules": rules}))
}
