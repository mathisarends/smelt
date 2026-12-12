//! `# smelt: ignore` comments with the statement spans of the Python tokenizer.
use super::source::{ParsedSource, SourceText};
use super::violation::Violation;
use regex::Regex;
use ruff_python_ast::token::TokenKind;
use ruff_text_size::Ranged;
use serde_json::Value;
use std::collections::HashMap;
use std::sync::LazyLock;

static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"#\s*smelt:\s*(?P<kind>ignore-file|ignore)\b(?:\[(?P<codes>[^\]]*)\])?(?:\s*--\s*(?P<reason>.*))?",
    )
    .expect("the directive pattern is valid")
});

pub struct Suppression {
    pub line: usize,
    /// The 0-based character column of the directive, as `tokenize` counts.
    pub column: usize,
    /// The byte offset of the directive within its line.
    byte_column: usize,
    pub file_level: bool,
    pub selector: String,
    pub rule: Option<String>,
    pub reason: Option<String>,
    span: Option<(usize, usize)>,
}

impl Suppression {
    pub fn resolve_names(mut self, names: &HashMap<&str, &str>) -> Self {
        self.rule = names
            .get(self.selector.as_str())
            .map(|code| (*code).to_owned());
        self
    }

    pub fn matches(&self, violation: &Violation) -> bool {
        !self.file_level
            && self.reason.is_some()
            && self.rule.as_ref() == Some(&violation.code)
            && (violation.line == Some(self.line)
                || self
                    .span
                    .zip(violation.line)
                    .is_some_and(|((first, last), line)| (first..=last).contains(&line)))
    }
}

pub fn parse(source: &ParsedSource) -> Vec<Suppression> {
    let tokens = source.parsed.tokens();
    let mut statements: Vec<(usize, usize, bool)> = Vec::new();
    let mut start: Option<(usize, bool)> = None;
    for token in tokens {
        let kind = token.kind();
        if kind == TokenKind::Newline {
            if let Some((first, is_import)) = start.take() {
                let (last, _) = source.text.position(usize::from(token.start()));
                statements.push((first, last, is_import));
            }
        } else if !matches!(
            kind,
            TokenKind::Comment
                | TokenKind::NonLogicalNewline
                | TokenKind::Indent
                | TokenKind::Dedent
                | TokenKind::EndOfFile
        ) && start.is_none()
        {
            let (line, _) = source.text.position(usize::from(token.start()));
            start = Some((line, matches!(kind, TokenKind::From | TokenKind::Import)));
        }
    }
    let mut found = Vec::new();
    for token in tokens {
        if token.kind() != TokenKind::Comment {
            continue;
        }
        let offset = usize::from(token.start());
        let comment = &source.text.text[offset..usize::from(token.end())];
        let Some(captures) = DIRECTIVE.captures(comment) else {
            continue;
        };
        let selector = captures
            .name("codes")
            .map_or("", |s| s.as_str())
            .trim()
            .to_owned();
        let reason = captures
            .name("reason")
            .map(|reason| reason.as_str().trim())
            .filter(|reason| !reason.is_empty())
            .map(str::to_owned);
        let (line, column) = source.text.position(offset);
        let before = &source.text.text[offset - column..offset];
        // Inline exceptions follow their statement; interior import comments stay local.
        let span = statements
            .iter()
            .find(|(first, last, is_import)| {
                *first <= line
                    && line <= *last
                    && (!is_import
                        || line == *first
                        || (line == *last && before.trim_start().starts_with([')', ']', '}'])))
            })
            .map(|(first, last, _)| (*first, *last));
        let byte_column = column + captures.get(0).map_or(0, |found| found.start());
        let line_start = offset - column;
        found.push(Suppression {
            line,
            column: source.text.text[line_start..line_start + byte_column]
                .chars()
                .count(),
            byte_column,
            file_level: &captures["kind"] == "ignore-file",
            selector,
            rule: None,
            reason,
            span,
        });
    }
    found
}

/// Edit just the selector, or remove the whole directive and any now-empty line.
pub fn directive_edit(
    text: &SourceText,
    suppression: &Suppression,
    replacement: Option<&str>,
) -> Option<Value> {
    let start = text.line_start(suppression.line);
    let end = text.line_end(suppression.line);
    let line = text.text[start..end].trim_end_matches(['\r', '\n']);
    let column = suppression.byte_column;
    let captures = DIRECTIVE_AT.captures(line.get(column..)?)?;
    if let Some(replacement) = replacement {
        let codes = captures.name("codes")?;
        return Some(text.edit(
            start + column + codes.start(),
            start + column + codes.end(),
            replacement,
        ));
    }
    let matched = captures.get(0)?;
    let directive_end = column + matched.end();
    let cut = line[..column].trim_end_matches([' ', '\t']).len();
    if line[..cut].trim().is_empty() && line[directive_end..].trim().is_empty() {
        return Some(text.edit(start, end, ""));
    }
    Some(text.edit(start + cut, start + directive_end, ""))
}

/// The directive at the start of a string, as `re.match` at a column finds it.
static DIRECTIVE_AT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!("^(?:{})", DIRECTIVE.as_str())).expect("the directive pattern is valid")
});
