//! The word budget and limits of a Markdown target.
use crate::checker::config::Request;
use crate::checker::settings::CatalogRule;
use serde_json::{Value, json};

const DOCUMENT_WORDS: &str = "docs/excess-document-words";
const DOCUMENT_BUDGET: &str = "docs/missing-document-budget";
const FORBIDDEN_DOCUMENT: &str = "docs/forbidden-document";
const PARAGRAPH_WORDS: &str = "docs/excess-paragraph-words";
const INSTRUCTION_WORDS: &str = "docs/excess-instruction-words";
/// The files coding agents load, which the instruction limit covers.
const INSTRUCTION_FILES: [&str; 2] = ["AGENTS.md", "CLAUDE.md"];

pub(super) struct Document {
    /// What `document_briefs` found about the file.
    brief: Value,
    paragraph_limit: Option<u64>,
    instruction_limit: Option<u64>,
}

impl Document {
    pub(super) fn new(request: &Request, path: &str, brief: Value) -> Self {
        let name = path.rsplit('/').next().unwrap_or(path);
        let markdown = brief["markdown"] == true;
        Self {
            brief,
            paragraph_limit: request.max_paragraph_words.filter(|_| markdown),
            instruction_limit: request
                .max_instruction_words
                .filter(|_| INSTRUCTION_FILES.contains(&name)),
        }
    }

    pub(super) fn planned(&self) -> bool {
        self.brief["planned"] == true
    }

    pub(super) fn applies(&self, code: &str) -> bool {
        let ignored = self.brief["ignored"]
            .as_array()
            .is_some_and(|codes| codes.iter().any(|ignored| ignored == code));
        if self.excluded() || ignored {
            return false;
        }
        match code {
            DOCUMENT_WORDS => !self.brief["pattern"].is_null(),
            DOCUMENT_BUDGET => self.brief["markdown"] == true,
            FORBIDDEN_DOCUMENT => self.brief["allowed"] == false,
            PARAGRAPH_WORDS => self.paragraph_limit.is_some(),
            INSTRUCTION_WORDS => self.instruction_limit.is_some(),
            _ => false,
        }
    }

    pub(super) fn instruction(&self, rule: &CatalogRule) -> String {
        match (
            rule.code.as_str(),
            self.paragraph_limit,
            self.instruction_limit,
        ) {
            (PARAGRAPH_WORDS, Some(limit), _) => {
                format!("Keep each Markdown paragraph within {limit} words")
            }
            (INSTRUCTION_WORDS, _, Some(limit)) => {
                format!("Keep instructions including @imports within {limit} words")
            }
            _ => rule.instruction.clone(),
        }
    }

    pub(super) fn summary(&self) -> String {
        if self.excluded() {
            return "Excluded from checks".to_owned();
        }
        let words = self.brief["words"].as_u64();
        let (Some(budget), Some(remaining)) = (
            self.brief["max_words"].as_u64(),
            self.brief["remaining"].as_i64(),
        ) else {
            return match words {
                Some(words) => format!("No matching budget · {} words", grouped(words)),
                None => "No matching budget".to_owned(),
            };
        };
        let side = if remaining < 0 { "over" } else { "left" };
        format!(
            "Budget {} words ({}) · {} used · {} {side}",
            grouped(budget),
            self.brief["pattern"].as_str().unwrap_or_default(),
            grouped(words.unwrap_or_default()),
            grouped(remaining.unsigned_abs()),
        )
    }

    pub(super) fn to_json(&self) -> Value {
        let mut data = self.brief.clone();
        data["paragraph_limit"] = json!(self.paragraph_limit);
        data["instruction_limit"] = json!(self.instruction_limit);
        data
    }

    fn excluded(&self) -> bool {
        self.brief["excluded"] == true
    }
}

/// `f"{number:,}"`.
fn grouped(number: u64) -> String {
    let digits = number.to_string();
    let mut text = String::with_capacity(digits.len() + digits.len() / 3);
    for (index, digit) in digits.chars().enumerate() {
        if index > 0 && (digits.len() - index).is_multiple_of(3) {
            text.push(',');
        }
        text.push(digit);
    }
    text
}

#[cfg(test)]
mod tests {
    use super::grouped;

    #[test]
    fn thousands_are_separated() {
        assert_eq!(
            [0, 999, 1000, 1_234_567].map(grouped),
            ["0", "999", "1,000", "1,234,567"]
        );
    }
}
