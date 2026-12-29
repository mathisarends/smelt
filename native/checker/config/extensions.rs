//! Resolve explicitly listed rule sources against the project snapshot.
use super::paths;
use super::schema::string_list;
use crate::checker::project_rules::{self, Plan};
use crate::checker::vfs;
use serde_json::{Value, json};
use std::path::{Path, PathBuf};

pub fn load(
    root: &Path,
    config: &mut Value,
    inputs: &mut Vec<PathBuf>,
) -> Result<Vec<Plan>, String> {
    let mut files = Vec::new();
    for pattern in string_list(config.get("extensions")) {
        let package = pattern.strip_prefix("package:");
        let from_package = package.is_some();
        let pattern = if let Some(spec) = package {
            let (distribution, name) = spec.split_once('/').unwrap_or((spec, spec));
            let valid = project_rules::pack::valid_part;
            if !valid(distribution) || !valid(name) {
                return Err(format!("invalid package source {pattern}"));
            }
            format!(".smelt/extensions/{name}.json")
        } else {
            pattern
        };
        let path = pattern.strip_suffix("*.py").unwrap_or(&pattern);
        if !pattern.starts_with(".smelt/")
            || !(pattern.ends_with(".py") || pattern.ends_with(".json"))
            || path.contains(['*', '?', '[', '\\', ':'])
            || pattern
                .split('/')
                .any(|part| matches!(part, "" | "." | ".."))
            || (path != pattern && !path.ends_with('/'))
        {
            return Err(format!(
                "expected .smelt/path.py or .smelt/directory/*.py, a .smelt/ JSON file or a package source, got {pattern}"
            ));
        }
        let mut matches = paths::glob(root, &pattern);
        matches.retain(|file| vfs::is_file(file));
        matches.sort();
        if matches.is_empty() {
            let hint = if from_package {
                "; run smelt extensions sync"
            } else {
                ""
            };
            return Err(format!("no rule files matched {pattern}{hint}"));
        }
        for file in matches {
            let name = paths::posix(
                file.strip_prefix(root)
                    .map_err(|_| "invalid extension path")?,
            );
            if !paths::resolve(&file).starts_with(root) {
                return Err(format!("{name} resolves outside the project"));
            }
            if inputs.contains(&file) {
                return Err(format!("duplicate extension {name}"));
            }
            let text = paths::read_text(&file).map_err(|error| format!("{name}: {error}"))?;
            files.push((name, text));
            inputs.push(file);
        }
    }
    if files.is_empty() {
        return Ok(Vec::new());
    }
    let layers = std::iter::once(&*config)
        .chain(
            config["members"]
                .as_object()
                .into_iter()
                .flat_map(|members| members.values()),
        )
        .filter_map(|scope| scope["architecture"]["layers"].as_object())
        .flat_map(|layers| layers.keys().cloned())
        .collect::<Vec<_>>();
    let members = config["__workspace_packages__"]
        .as_object()
        .into_iter()
        .flat_map(|packages| packages.keys().cloned())
        .collect::<Vec<_>>();
    let plans = project_rules::compile(&files, &layers, &members)?;
    config["__extension_sources__"] = json!(files);
    Ok(plans)
}
