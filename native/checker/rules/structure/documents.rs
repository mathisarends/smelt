use super::{StructureContext, StructureFinding, words};
use crate::checker::files::DocumentBudget;
use crate::checker::vfs;
use serde_json::json;

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let files = context.files;
    files
        .document_paths()
        .iter()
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
            "Cut at least {excess} {unit}. Remove repeated guidance or link to a focused reference."
        ),
        ..StructureFinding::default()
    }
}
