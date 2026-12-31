//! Prefer a concrete repair over a second suggestion for the same source fact.
use crate::checker::analysis::repr::str_repr;
use crate::checker::violation::Violation;
use std::collections::HashSet;

/// Run per file after filtering and suppressions, so a hidden rule cannot mask a finding.
pub(in crate::checker) fn resolve(found: &mut Vec<Violation>) {
    if found.len() < 2 {
        return;
    }
    let mut comments = Vec::new();
    let mut docstrings = HashSet::new();
    let mut literals = HashSet::new();
    for item in found.iter() {
        match item.code.as_str() {
            "layout/forbidden-comment" => {
                if let Some(first) = item.line {
                    comments.push(first..=item.end_line.unwrap_or(first));
                }
            }
            "layout/forbidden-docstring" | "layout/module-docstring-convention" => {
                docstrings.insert(item.line);
            }
            "typing/literal-duplicates-enum" => {
                if let Some(label) = item.expected["literal"].as_str() {
                    literals.insert(label.to_owned());
                }
            }
            "modeling/prefer-str-enum-alias" => {
                if let Some(values) = item.expected["values"].as_array() {
                    let mut members: Vec<_> = values
                        .iter()
                        .filter_map(|v| v.as_str())
                        .map(str_repr)
                        .collect();
                    members.sort();
                    literals.insert(format!("Literal[{}]", members.join(", ")));
                }
            }
            _ => {}
        }
    }
    found.retain(|item| match item.code.as_str() {
        "layout/redundant-comment" if item.expected["kind"] == "comment" => !item
            .line
            .is_some_and(|line| comments.iter().any(|block| block.contains(&line))),
        "layout/redundant-comment" if item.expected["kind"] == "docstring" => {
            !docstrings.contains(&item.line)
        }
        "typing/duplicate-literal-type" => !item.expected["literal"]
            .as_str()
            .is_some_and(|literal| literals.contains(literal)),
        _ => true,
    });
}
