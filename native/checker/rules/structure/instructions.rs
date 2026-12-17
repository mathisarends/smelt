//! docs/excess-instruction-words: an agent instruction file that loads more words than the budget.
use super::{StructureContext, StructureFinding, words};
use crate::checker::files::relative_path;
use crate::checker::vfs;
use serde_json::{Map, Value, json};
use std::collections::HashSet;
use std::path::{Path, PathBuf};

/// How many nested `@` imports Claude Code follows from an instruction file.
const IMPORT_DEPTH: usize = 4;
/// How many more words a file over the budget may gain before it is a new finding.
const STEP: usize = 50;

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let Some(maximum) = context.max_instruction_words else {
        return Vec::new();
    };
    let root = &context.files.root;
    context
        .files
        .instruction_paths()
        .iter()
        .filter_map(|path| {
            let loaded = loaded_files(root, path);
            let total = loaded.iter().map(|(_, words)| words).sum();
            (total > maximum).then(|| finding(path, &loaded, total, maximum))
        })
        .collect()
}

fn finding(path: &str, loaded: &[(String, u64)], total: u64, maximum: u64) -> StructureFinding {
    let message = if let [_] = loaded {
        format!("{path} loads {total} words at session start; the budget is {maximum}")
    } else {
        let parts: Vec<String> = loaded
            .iter()
            .map(|(file, words)| format!("{file} {words}"))
            .collect();
        format!(
            "{path} loads {total} words at session start with its imports ({}); the budget is {maximum}",
            parts.join(", ")
        )
    };
    let files: Map<String, Value> = loaded
        .iter()
        .map(|(file, words)| (file.clone(), json!(words)))
        .collect();
    StructureFinding {
        message,
        path: path.to_owned(),
        expected: json!({
            "max_instruction_words": maximum,
            "words": total,
            "files": files,
            "word_edges": words::overrun(total, maximum, STEP),
        }),
        hint: "Delete what a check, the code or `smelt context` already says, turn a repeated \
               correction into a check, and keep the instructions that need judgment."
            .to_owned(),
        ..StructureFinding::default()
    }
}

/// The files an agent loads for the instruction file `path`, each with its word
/// count: the file itself, then the Markdown files it imports, depth first.
fn loaded_files(root: &Path, path: &str) -> Vec<(String, u64)> {
    let mut loaded = Vec::new();
    let mut seen = HashSet::new();
    visit(root, &root.join(path), 0, &mut seen, &mut loaded);
    loaded
}

fn visit(
    root: &Path,
    file: &Path,
    depth: usize,
    seen: &mut HashSet<PathBuf>,
    loaded: &mut Vec<(String, u64)>,
) {
    let Ok(real) = vfs::canonicalize(file) else {
        return;
    };
    if !real.starts_with(root) || !seen.insert(real) {
        return;
    }
    let Ok(text) = vfs::read_to_string(file) else {
        return;
    };
    loaded.push((relative_path(root, file), words::count(&text)));
    if depth == IMPORT_DEPTH {
        return;
    }
    let directory = file.parent().unwrap_or(root);
    for import in imports(&text) {
        let target = directory.join(import);
        if import.ends_with(".md") && vfs::is_file(&target) {
            visit(root, &target, depth + 1, seen, loaded);
        }
    }
}

/// The relative paths of the `@path` imports in `text`, outside code blocks and
/// code spans, as Claude Code reads them.
fn imports(text: &str) -> Vec<&str> {
    let mut found = Vec::new();
    let mut fence: Option<&str> = None;
    for line in text.lines() {
        let trimmed = line.trim_start();
        let marker = ["```", "~~~"]
            .into_iter()
            .find(|marker| trimmed.starts_with(marker));
        if let Some(marker) = marker {
            match fence {
                Some(open) if open == marker => fence = None,
                None => fence = Some(marker),
                Some(_) => {}
            }
            continue;
        }
        if fence.is_some() {
            continue;
        }
        for (index, segment) in line.split('`').enumerate() {
            if index % 2 == 1 {
                continue;
            }
            found.extend(segment.split_whitespace().filter_map(|word| {
                word.strip_prefix('@')
                    .filter(|path| !path.is_empty() && !path.starts_with(['~', '/', '\\']))
            }));
        }
    }
    found
}

#[cfg(test)]
mod tests {
    use super::imports;

    #[test]
    fn imports_skip_code_and_home_paths() {
        let text = "Read @AGENTS.md and @docs/agents.md\n`@inline.md` @~/home.md\n```\n@fenced.md\n```\nmail@example.com @/abs.md";
        assert_eq!(imports(text), ["AGENTS.md", "docs/agents.md"]);
    }
}
