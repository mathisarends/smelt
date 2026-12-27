//! layout/forbidden-comment: comments under a package's `comments: forbid` convention.
use super::{Finding, RuleInput};
use crate::checker::analysis::comments::{Comments, open_mapping_reason, tool_suppressions};
use crate::checker::violation::Violation;
use regex::Regex;
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::sync::LazyLock;

/// A `#` segment that starts with a tool directive in that tool's own syntax. Codes and
/// options are single tokens, so no prose fits into a directive.
static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
    let codes = r"\[ [\w./-]+ (?: \s*,\s* [\w./-]+ )* \]";
    let option = r#"[a-z]+(?:-[a-z]+)+ (?: \s*=\s* (?: "[^"]*" | '[^']*' | [\w.-]+ ) )?"#;
    let severity = r"(?: true | false | none | information | warning | error )";
    let pattern = format!(
        r"(?ix)\A\s*(?:
            (?: (?: ruff | flake8 ) \s*:\s* )? noqa \b (?: \s*:\s* [a-z]+[0-9]+ (?: [\s,]+ [a-z]+[0-9]+ )* )?
          | nosec \b (?: \s*:?\s* b[0-9]+ (?: [\s,]+ b[0-9]+ )* )?
          | pylint \s*:\s* (?: (?: disable-next | disable | enable ) \s*=\s* [\w-]+ (?: \s*,\s* [\w-]+ )* | skip-file \b )
          | (?: type | pyright | pyrefly | ty ) \s*:\s* ignore \b (?: {codes} )?
          | pyre- (?: ignore-all-errors | ignore | fixme | strict | unsafe ) \b (?: {codes} )?
          | pyright \s*:\s* (?: basic | standard | strict ) \b
          | pyright \s*:\s* [a-z]+ \s*=\s* {severity} (?: \s*,\s* [a-z]+ \s*=\s* {severity} )*
          | mypy \s*:\s* {option} (?: \s*,\s* {option} )*
          | pragma \s*:\s* no \s+ (?: cover | branch ) \b
          | smelt \s*:\s* ignore (?: -file | -next )? \b (?: {codes} )?
          | fmt \s*:\s* (?: on | off | skip ) \b
          | (?: ruff \s*:\s* )? isort \s*:\s* (?: skip_file | skip | off | on | split ) \b
          | yapf \s*:\s* (?: disable | enable ) \b
        )"
    );
    Regex::new(&pattern).expect("the directive pattern is valid")
});

/// `# smelt: ignore`, whose reason `meta/missing-suppression-reason` asks for.
static SMELT_SUPPRESSION: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\A\s*smelt\s*:\s*ignore").expect("the pattern is valid"));

/// An encoding declaration, which PEP 263 allows on the first two lines.
static ENCODING: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"coding[:=]\s*[-\w.]+").expect("the pattern is valid"));

/// The first line of a license header.
static LICENSE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\A#\s*(?:copyright\b|\(c\)|©|spdx-|licensed\s+(?:to|under)\b)")
        .expect("the pattern is valid")
});

const HINT: &str = "Say it in code instead: a name or type for what a value means, a test \
    named after the reason for a special case, a scoped `ignore` entry in smelt.yml for an \
    exception to a rule, an issue for open work and the commit message for why the code \
    changed.";
const DIRECTIVE_HINT: &str = "Keep the tool directive alone. Text before it is a comment, and \
    text after it is accepted only as the reason a suppression such as `noqa` or \
    `type: ignore` needs; say anything else in code.";

/// How a comment relates to the tool directives in it.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Directive {
    /// No directive: the comment is prose.
    Absent,
    /// The comment starts with a directive and adds only the reason a suppression needs.
    Alone,
    /// The comment has a directive and other text: before it, or after one that takes no reason.
    WithText,
}

/// Consecutive comment lines that are reported together.
struct Block<'a> {
    first: usize,
    last: usize,
    offset: usize,
    standalone: bool,
    directive: bool,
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
        let directive = directive(text);
        if directive == Directive::Alone || (line < first_code && is_declaration(line, text)) {
            continue;
        }
        let standalone = comments.is_standalone(line);
        let directive = directive == Directive::WithText;
        match blocks.last_mut() {
            Some(block) if standalone && block.standalone && block.last + 1 == line => {
                block.last = line;
                block.directive |= directive;
                block.texts.push(text);
            }
            _ => blocks.push(Block {
                first: line,
                last: line,
                offset,
                standalone,
                directive,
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
        .map(|block| {
            let lines = block.last - block.first + 1;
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
            input.violation(Finding {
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
                    "directive": block.directive,
                    "automatic_rewrite": false,
                }),
                hint: if block.directive {
                    DIRECTIVE_HINT
                } else {
                    HINT
                }
                .to_owned(),
                fix: None,
            })
        })
        .collect()
}

/// Whether a comment is a tool directive alone, which other rules govern.
fn directive(text: &str) -> Directive {
    if open_mapping_reason(text).is_some_and(|reason| !reason.is_empty()) {
        return Directive::Alone;
    }
    let segments: Vec<&str> = text.split('#').skip(1).collect();
    if !segments.iter().any(|segment| DIRECTIVE.is_match(segment)) {
        return Directive::Absent;
    }
    let leads = segments
        .first()
        .is_some_and(|segment| DIRECTIVE.is_match(segment));
    let reasoned = !tool_suppressions(text).is_empty()
        || segments
            .iter()
            .any(|segment| SMELT_SUPPRESSION.is_match(segment));
    if leads && (reasoned || !segments.iter().any(|segment| has_text(segment))) {
        Directive::Alone
    } else {
        Directive::WithText
    }
}

/// Whether a segment says something besides the directives it starts with.
fn has_text(segment: &str) -> bool {
    let mut rest = segment;
    while let Some(found) = DIRECTIVE.find(rest) {
        rest = rest[found.end()..].trim_start_matches(|character: char| {
            character.is_whitespace() || ",;".contains(character)
        });
    }
    rest.chars().any(char::is_alphanumeric)
}

/// A shebang or an encoding declaration at the top of the file.
fn is_declaration(line: usize, text: &str) -> bool {
    (line == 1 && text.starts_with("#!")) || (line <= 2 && ENCODING.is_match(text))
}

/// A block whose first line opens a license header.
fn is_license(block: &Block<'_>) -> bool {
    block.standalone
        && block
            .texts
            .first()
            .is_some_and(|text| LICENSE.is_match(text))
}
