use super::{StructureContext, StructureFinding, words};
use crate::checker::config::{Request, models::document_glob};
use crate::checker::files::{DocumentBudget, FileIndex};
use crate::checker::ignores::Ignores;
use crate::checker::vfs;
use serde_json::{Value, json};
use std::path::{Component, Path};

const SKILL_PATH: &str = ".agents/skills/smelt/SKILL.md";
const BUNDLED_SKILL: &str = include_str!("../../../../smelt/skills/smelt/SKILL.md");

fn installed_skill(files: &FileIndex, path: &str) -> bool {
    path == SKILL_PATH
        && vfs::read_to_string(&files.root.join(path))
            .is_ok_and(|text| text.replace("\r\n", "\n") == BUNDLED_SKILL.replace("\r\n", "\n"))
}

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let files = context.files;
    files
        .document_paths()
        .iter()
        .filter(|path| !installed_skill(files, path))
        .filter_map(|path| {
            let budget = files.document_budget(path)?;
            let text = vfs::read_to_string(&files.root.join(path)).ok()?;
            let count = words::count(&text);
            (count > budget.maximum).then(|| finding(path, budget, count))
        })
        .collect()
}

fn finding(path: &str, budget: &DocumentBudget, count: u64) -> StructureFinding {
    let maximum = budget.maximum;
    let excess = count - maximum;
    let unit = if excess == 1 { "word" } else { "words" };
    StructureFinding {
        message: format!(
            "{path} has {count} words, exceeding the {maximum}-word budget for {}",
            budget.glob
        ),
        path: path.to_owned(),
        expected: json!({
            "pattern": budget.glob,
            "max_words": maximum,
            "words": count,
            "word_edges": words::overrun(count, maximum, words::STEP),
        }),
        hint: format!(
            "Cut at least {excess} {unit}, starting with repetition. Link to an existing reference for detail."
        ),
        ..StructureFinding::default()
    }
}

pub fn missing(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let files = context.files;
    files.markdown_paths()
        .filter(|path| files.document_budget(path).is_none() && !installed_skill(files, path))
        .map(|path| StructureFinding {
            path: path.clone(),
            message: format!("{path} has no matching word budget in docs.budgets"),
            hint: "Add a matching limit to docs.budgets or explain the exception in ignore for docs/missing-document-budget.".to_owned(),
            ..StructureFinding::default()
        })
        .collect()
}

pub fn unmatched(request: &Request, files: &FileIndex) -> Vec<Value> {
    files.document_budgets.iter().filter_map(|budget| {
        if files.document_paths().iter().any(|path| budget.pattern.matches(path)) {
            return None;
        }
        // Origins retain the spelling in YAML, including ./ and backslashes.
        let key = request.origins.keys().find(|key| {
            key.strip_prefix("docs.budgets.").is_some_and(|raw| {
                document_glob(raw).is_ok_and(|normalized| normalized == budget.glob)
            })
        }).cloned().unwrap_or_else(|| format!("docs.budgets.{}", budget.glob));
        let source = request.policy_source(&key);
        if request.root.join(&source) != request.config_path {
            return None;
        }
        Some(json!({
            "key": key, "source": source,
            "message": format!("\"{}\" matches no file after exclusions. Correct the glob or remove the unused budget.", budget.glob),
        }))
    }).collect()
}

pub(in crate::checker) fn briefs(
    request: &Request,
    files: &FileIndex,
    ignores: &Ignores<'_>,
) -> Result<Value, String> {
    let mut briefs = json!({});
    for path in &request.document_targets {
        let relative = Path::new(path);
        if !path.ends_with(".md")
            || relative
                .components()
                .any(|c| !matches!(c, Component::Normal(_)))
        {
            continue;
        }
        let absolute = files.root.join(relative);
        let excluded = files.excluded_document(path);
        let existing = vfs::is_file(&absolute);
        if vfs::is_dir(&absolute)
            || (existing
                && !vfs::canonicalize(&absolute).is_ok_and(|real| real.starts_with(&files.root)))
        {
            continue;
        }
        let count = if existing && !excluded {
            let text = vfs::read_to_string(&absolute)
                .map_err(|error| format!("cannot read {path}: {error}"))?;
            Some(words::count(&text))
        } else {
            None
        };
        let managed = !excluded && installed_skill(files, path);
        let budget = files
            .document_budget(path)
            .filter(|_| !excluded && !managed);
        let mut ignored: Vec<_> = ignores
            .entries
            .iter()
            .filter(|entry| entry.matches_path(path))
            .flat_map(|entry| entry.codes.iter().filter(|code| code.starts_with("docs/")))
            .map(String::as_str)
            .collect();
        if managed {
            ignored.push("docs/missing-document-budget");
        }
        briefs[path] = json!({
            "excluded": excluded,
            "planned": !existing,
            "markdown": !excluded && files.is_markdown(path),
            "words": count,
            "pattern": budget.map(|b| &b.glob),
            "max_words": budget.map(|b| b.maximum),
            "remaining": budget.map(|b| i128::from(b.maximum) - i128::from(count.unwrap_or_default())),
            "ignored": ignored,
        });
    }
    Ok(briefs)
}
