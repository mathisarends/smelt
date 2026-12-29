//! Findings in the wire format of `Violation.to_json`.
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::cmp::Ordering;
use std::fmt::Write;

const DOCS_BASE_URL: &str = "https://github.com/mathisarends/smelt/blob/main/docs/rules";

pub(crate) fn docs_url(code: &str) -> String {
    if code
        .split_once('/')
        .is_some_and(|(family, _)| !super::rules::builtin_family(family))
    {
        return format!(
            "{}/project-rules.md",
            DOCS_BASE_URL.trim_end_matches("/rules")
        );
    }
    format!("{DOCS_BASE_URL}/{code}.md")
}

#[derive(Clone)]
pub struct ImportLink {
    pub importer: String,
    pub imported: String,
    pub line: Option<usize>,
}

pub struct Violation {
    pub code: String,
    pub rule: String,
    pub category: String,
    pub message: String,
    pub path: String,
    pub line: Option<usize>,
    pub column: Option<usize>,
    pub end_line: Option<usize>,
    pub end_column: Option<usize>,
    pub source_module: Option<String>,
    pub target_module: Option<String>,
    pub import_chain: Vec<ImportLink>,
    pub feature: Option<String>,
    pub layer: Option<String>,
    pub edge: Option<String>,
    pub expected: Value,
    pub hint: Option<String>,
    pub fix: Option<Value>,
}

impl Violation {
    pub fn compare(left: &Self, right: &Self) -> Ordering {
        (
            &left.path,
            left.line.unwrap_or(0),
            left.column.unwrap_or(0),
            &left.code,
            &left.message,
        )
            .cmp(&(
                &right.path,
                right.line.unwrap_or(0),
                right.column.unwrap_or(0),
                &right.code,
                &right.message,
            ))
    }

    pub fn to_json(&self) -> Value {
        let mut data = json!({
            "id": self.finding_id(),
            "code": self.code,
            "rule": self.rule,
            "category": self.category,
            "message": self.message,
            // A project-wide finding has no path.
            "path": (!self.path.is_empty()).then_some(&self.path),
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "end_column": self.end_column,
            "feature": self.feature,
            "layer": self.layer,
            "member": null,
            "source_module": self.source_module,
            "target_module": self.target_module,
            "edge": self.edge,
            "expected": self.expected,
            "hint": self.hint,
            "fix": self.fix,
            "docs_url": docs_url(&self.code),
        });
        if !self.import_chain.is_empty() {
            let chain: Vec<Value> = self
                .import_chain
                .iter()
                .map(|link| {
                    json!({
                        "importer": link.importer,
                        "imported": link.imported,
                        "line": link.line,
                    })
                })
                .collect();
            data["import_chain"] = Value::Array(chain);
        }
        data
    }

    fn finding_id(&self) -> String {
        let payload = format!(
            "{}\x1f{}\x1f{}\x1f{}\x1f{}",
            self.code,
            self.path,
            self.line.unwrap_or(0),
            self.column.unwrap_or(0),
            self.message
        );
        let digest = Sha256::digest(payload.as_bytes());
        let mut id = String::with_capacity(12);
        for byte in &digest[..6] {
            write!(id, "{byte:02x}").expect("writing to a string cannot fail");
        }
        id
    }
}
