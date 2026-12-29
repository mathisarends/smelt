//! Compare findings with those from the Git revision under the current policy.
use super::finding::Finding;
use super::pyjson::truthy;
use super::pytext::{display, squash};
use serde_json::Value;
use std::collections::HashMap;

pub fn new_findings(
    before: &[(Finding, String)],
    findings: Vec<Finding>,
    mut snippet: impl FnMut(&Finding) -> Result<String, ()>,
) -> Result<Vec<Finding>, ()> {
    let mut available = HashMap::<String, usize>::new();
    for (finding, line) in before {
        for key in fingerprints(finding, &semantic_edges(finding), line) {
            *available.entry(key).or_default() += 1;
        }
    }
    let mut new = Vec::new();
    for finding in findings {
        let edges = semantic_edges(&finding);
        let text = if edges.is_empty() && finding.target_module.as_deref().is_none_or(str::is_empty)
        {
            snippet(&finding)?
        } else {
            String::new()
        };
        let mut added = false;
        for key in fingerprints(&finding, &edges, &text) {
            match available.get_mut(&key) {
                Some(count) if *count > 0 => *count -= 1,
                _ => added = true,
            }
        }
        if added {
            new.push(finding);
        }
    }
    Ok(new)
}

/// `fingerprint`: an import finding uses its edge, any other its line.
fn fingerprint(finding: &Finding, snippet: &str) -> String {
    let targeted = finding
        .target_module
        .as_deref()
        .is_some_and(|module| !module.is_empty());
    let normalized = if targeted {
        String::new()
    } else {
        squash(snippet)
    };
    let mut payload = [
        finding.rule.as_str(),
        finding.path.as_deref().unwrap_or(""),
        finding.source_module.as_deref().unwrap_or(""),
        finding.target_module.as_deref().unwrap_or(""),
        &normalized,
    ]
    .join("\x1f");
    if finding.code == "idioms/fallback-on-falsy-value"
        && let Some(scope) = scope(finding)
    {
        payload.push('\x1f');
        payload.push_str(scope);
    }
    if finding.rule == "visibility/prefer-private-symbol"
        && finding.expected_get("test_references").is_some_and(truthy)
    {
        payload.push_str("\x1ftest-access");
    }
    payload
}

/// `_scope`: the definition or scope a typing finding is about.
fn scope(finding: &Finding) -> Option<&str> {
    let definition = finding.expected_get("definition");
    let value = if definition.is_some_and(truthy) {
        definition
    } else {
        finding.expected_get("scope")
    };
    value
        .and_then(Value::as_str)
        .filter(|scope| !scope.is_empty())
}

fn fingerprints(finding: &Finding, edges: &[String], snippet: &str) -> Vec<String> {
    if edges.is_empty() {
        return vec![fingerprint(finding, snippet)];
    }
    let code = finding.rule.as_str();
    let prefix = if finding.code == "architecture/import-cycle" {
        code.to_owned()
    } else {
        format!(
            "{code}\x1f{}\x1f{}",
            finding.path.as_deref().unwrap_or("None"),
            finding.source_module.as_deref().unwrap_or("None"),
        )
    };
    edges
        .iter()
        .map(|edge| format!("{prefix}\x1f{edge}"))
        .collect()
}

/// `_semantic_edges`: the architecture edges one finding stands for.
fn semantic_edges(finding: &Finding) -> Vec<String> {
    let Some(field) = edge_field(&finding.code) else {
        return Vec::new();
    };
    match finding.expected.as_ref() {
        Some(expected) if !expected.is_empty() => match expected.get(field) {
            Some(Value::Array(edges)) => edges.iter().map(display).collect(),
            _ => Vec::new(),
        },
        _ => Vec::new(),
    }
}

fn edge_field(code: &str) -> Option<&'static str> {
    Some(match code {
        "architecture/import-cycle" => "cyclic_edges",
        "api/missing-facade-export" => "export_edges",
        "complexity/excess-module-imports" => "import_edges",
        "layout/definition-order" => "ordering_edges",
        "idioms/prefer-match-type-dispatch" => "dispatch_edges",
        "typing/duplicate-literal-type" => "literal_edges",
        "modeling/parallel-record-fields" => "pairing_edges",
        "idioms/loop-invariant-collection" => "lookup_edges",
        "complexity/excess-boolean-terms" | "complexity/excess-boolean-nesting" => {
            "condition_edges"
        }
        "complexity/excess-comprehension-steps" => "comprehension_edges",
        "complexity/excess-constructor-decisions" => "decision_edges",
        "complexity/excess-private-definitions" => "definition_edges",
        "api/deep-reexport" | "api/foreign-reexport" => "reexport_edges",
        "tests/excess-patches" => "patch_edges",
        "tests/duplicate-test-double" => "double_edges",
        "docs/excess-paragraph-words" => "paragraph_edges",
        "docs/excess-document-words" | "docs/excess-instruction-words" => "word_edges",
        _ => return None,
    })
}
