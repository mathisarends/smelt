//! layout/forbidden-comment: comments under a package's `comments: forbid` convention.
use super::{Finding, RuleInput};
use crate::checker::analysis::comments::Comments;
use crate::checker::violation::Violation;
use regex::Regex;
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::sync::LazyLock;

/// A `#` segment that starts a tool directive; the text after it is the directive's reason.
static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?ix)\A\s*(?:
            noqa\b | nosec\b
          | (?: type | pyright | pyre | pyrefly | ty | mypy | pylint | pragma | smelt | fmt
              | yapf | ruff | flake8 | isort | coverage ) \s*:
        )",
    )
    .expect("the directive pattern is valid")
});

/// An encoding declaration, which PEP 263 allows on the first two lines.
static ENCODING: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"coding[:=]\s*[-\w.]+").expect("the pattern is valid"));

static LICENSE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(?:copyright|license|spdx-license-identifier)\b")
        .expect("the pattern is valid")
});

/// An issue reference or a link, as `tests/missing-skip-reason` accepts by default.
static REFERENCE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"#\d+|https?://\S+").expect("the pattern is valid"));

const HINT: &str = "Say it in code instead: a name or type for what a value means, a test \
    named after the reason for a special case, a scoped `ignore` entry in smelt.yml for an \
    exception to a rule, an issue for open work. A comment may stay only as one line with an \
    issue reference or link.";
const SHORTEN_HINT: &str = "Shorten the comment to one line with the reference; the linked \
    page holds the explanation, and what the code needs to say belongs in names and tests.";

/// Consecutive comment lines that are reported together.
struct Block<'a> {
    first: usize,
    last: usize,
    offset: usize,
    standalone: bool,
    texts: Vec<&'a str>,
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let Some(contract) = input.contracts.policy_for(&input.source.module, "comments") else {
        return Vec::new();
    };
    if contract.value.as_str() != Some("forbid") {
        return Vec::new();
    }
    let comments = Comments::scan(input.parsed);
    let first_code = input
        .parsed
        .module()
        .body
        .first()
        .map_or(usize::MAX, |statement| input.place(statement.start()).0);
    let mut blocks: Vec<Block<'_>> = Vec::new();
    for (line, offset, text) in comments.ordered() {
        if is_directive(text) || (line < first_code && is_declaration(line, text)) {
            continue;
        }
        let standalone = comments.is_standalone(line);
        match blocks.last_mut() {
            Some(block) if standalone && block.standalone && block.last + 1 == line => {
                block.last = line;
                block.texts.push(text);
            }
            _ => blocks.push(Block {
                first: line,
                last: line,
                offset,
                standalone,
                texts: vec![text],
            }),
        }
    }
    if blocks
        .first()
        .is_some_and(|block| block.last < first_code && is_license(block))
    {
        blocks.remove(0);
    }
    blocks
        .into_iter()
        .filter_map(|block| {
            let lines = block.last - block.first + 1;
            let reference = block.texts.iter().any(|text| REFERENCE.is_match(text));
            if lines == 1 && reference {
                return None;
            }
            let column = input
                .place(TextSize::try_from(block.offset).unwrap_or_default())
                .1;
            let message = if lines == 1 {
                format!("{} forbids comments", contract.label)
            } else {
                format!(
                    "{} forbids comments; this block has {lines} lines",
                    contract.label
                )
            };
            Some(input.violation(Finding {
                message,
                line: block.first,
                column,
                end_line: Some(block.last),
                end_column: None,
                expected: json!({
                    "contract": contract.contract,
                    "comments": "forbid",
                    "kind": if block.standalone { "standalone" } else { "trailing" },
                    "lines": lines,
                    "reference": reference,
                    "automatic_rewrite": false,
                }),
                hint: if reference { SHORTEN_HINT } else { HINT }.to_owned(),
                fix: None,
            }))
        })
        .collect()
}

/// Whether a comment carries a tool directive, whose reason other rules govern.
fn is_directive(text: &str) -> bool {
    text.split('#')
        .skip(1)
        .any(|segment| DIRECTIVE.is_match(segment))
}

/// A shebang or an encoding declaration at the top of the file.
fn is_declaration(line: usize, text: &str) -> bool {
    (line == 1 && text.starts_with("#!")) || (line <= 2 && ENCODING.is_match(text))
}

fn is_license(block: &Block<'_>) -> bool {
    block.standalone && block.texts.iter().any(|text| LICENSE.is_match(text))
}
