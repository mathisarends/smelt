//! Static project policy. Frontends produce plans. The engine consumes source facts.
mod author;
mod coverage;
mod engine;
pub(crate) mod pack;
mod plan;
mod python;
mod source;
mod words;

pub(super) use coverage::scope_findings;
pub(super) use engine::ImportFact;
pub use plan::{Plan, Query};
pub(super) use source::check;

use super::settings::{CatalogRule, RuleDomain};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::HashSet;

impl From<&Plan> for CatalogRule {
    fn from(plan: &Plan) -> Self {
        Self {
            domain: if matches!(plan.query, Query::Import(_)) {
                RuleDomain::Architecture
            } else {
                RuleDomain::Style
            },
            code: plan.code.clone(),
            name: plan.code.clone(),
            category: "project".into(),
            enabled_by_default: false,
            scope: "source".into(),
            requires: if plan.structure_selector().is_some() {
                vec!["syntax".into(), "files".into()]
            } else if matches!(plan.query, Query::Import(_)) {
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
    let mut plans = Vec::new();
    let mut codes = HashSet::new();
    for (path, text) in files {
        if path.ends_with(".json") {
            pack::compile(path, text, &mut plans, &mut codes)
                .map_err(|error| format!("{path}: {error}"))?;
        } else {
            python::compile(path, text, &mut plans, &mut codes)?;
        }
    }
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

#[derive(Deserialize)]
#[serde(untagged)]
enum Command {
    Build { source: String, path: String },
    ValidatePacks { manifests: Vec<(String, String)> },
    Catalog(Request),
}

pub fn metadata() -> Result<Value, String> {
    let command =
        serde_json::from_reader(std::io::stdin().lock()).map_err(|error| error.to_string())?;
    let request = match command {
        Command::Build { source, path } => return author::build(&path, &source),
        Command::ValidatePacks { manifests } => {
            // Sync validates every snapshot before writing. Member and layer names
            // are resolved by compile() when the consumer loads its full policy.
            let mut codes = HashSet::new();
            for (path, text) in manifests {
                pack::compile(&path, &text, &mut Vec::new(), &mut codes)
                    .map_err(|error| format!("{path}: {error}"))?;
            }
            return Ok(json!({}));
        }
        Command::Catalog(request) => request,
    };
    let plans = compile(&request.files, &request.layers, &request.members)?;
    let rules: Vec<_> = plans.iter().map(rule_metadata).collect();
    Ok(json!({"rules": rules}))
}

fn rule_metadata(plan: &Plan) -> Value {
    let pack = plan.pack.as_ref().map(|rule| {
        json!({
            "doc":rule.doc,
            "roots":rule.imports,
            "structure":plan.structure_selector().is_some(),
        })
    });
    json!({
        "pack":pack,
        "imports":matches!(plan.query,Query::Import(_)),
        "code":plan.code,
        "summary":plan.summary(),
        "hint":plan.hint,
        "layer":plan.scope.layer,
    })
}
