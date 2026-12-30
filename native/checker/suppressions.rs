//! `# smelt: ignore` comments with the statement spans of the Python tokenizer.
use super::analysis::namespace::resolve_relative;
use super::analysis::walk::{TreeNode, tree_nodes};
use super::patterns::is_within;
use super::source::{ParsedSource, SourceText};
use super::violation::Violation;
use regex::Regex;
use ruff_python_ast::Stmt;
use ruff_python_ast::token::TokenKind;
use ruff_text_size::Ranged;
use serde_json::Value;
use std::collections::HashMap;
use std::sync::LazyLock;

static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"#\s*smelt:\s*(?P<kind>ignore-file|ignore-next|ignore)\b(?:\[(?P<codes>[^\]]*)\])?(?:\s*--\s*(?P<reason>.*))?",
    )
    .expect("the directive pattern is valid")
});

/// How a directive is spelled.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// `ignore`: the statement it stands beside, or on its own line the one that follows.
    Ignore,
    /// `ignore-next`, the retired spelling of an `ignore` on its own line.
    Next,
    /// `ignore-file`, which no longer suppresses anything.
    File,
}

/// The findings a directive covers.
enum Scope {
    /// Every finding from the first to the last line.
    Lines(usize, usize),
    /// The names a multiline import lists on `line`: findings on that line, and
    /// findings at the import's `header` about the whole import or these names.
    ImportNames {
        line: usize,
        header: usize,
        names: Vec<String>,
    },
    /// Nothing: a directive before no statement, or `ignore-next` beside code.
    Nothing,
}

pub struct Suppression {
    pub line: usize,
    /// The 0-based character column of the directive, as `tokenize` counts.
    pub column: usize,
    /// The byte offset of the directive within its line.
    byte_column: usize,
    pub kind: Kind,
    /// Whether the directive is a line of its own, which covers the statement below it.
    pub alone: bool,
    pub selector: String,
    pub rule: Option<String>,
    pub reason: Option<String>,
    scope: Scope,
    /// The lines a misplaced directive was probably written for: the statement
    /// it stands in, or the one after a comment on its own line.
    pub near: Option<(usize, usize)>,
}

impl Suppression {
    pub fn resolve_names(mut self, names: &HashMap<&str, &str>) -> Self {
        self.rule = names
            .get(self.selector.as_str())
            .map(|code| (*code).to_owned());
        self
    }

    pub fn matches(&self, violation: &Violation) -> bool {
        if self.kind == Kind::File
            || self.reason.is_none()
            || self.rule.as_ref() != Some(&violation.code)
        {
            return false;
        }
        let Some(line) = violation.line else {
            return false;
        };
        match &self.scope {
            Scope::Lines(first, last) => (*first..=*last).contains(&line),
            Scope::ImportNames {
                line: own,
                header,
                names,
            } => {
                line == *own
                    || (line == *header
                        && violation.target_module.as_deref().is_none_or(|target| {
                            names
                                .iter()
                                .any(|name| is_within(name, target) || is_within(target, name))
                        }))
            }
            Scope::Nothing => false,
        }
    }

    /// The lines the directive covers, as a finding names them.
    pub fn covered_lines(&self) -> String {
        match &self.scope {
            Scope::Lines(first, last) if first == last => format!("line {first}"),
            Scope::Lines(first, last) => format!("lines {first}-{last}"),
            Scope::ImportNames { line, header, .. } => {
                format!("line {line} and the import on line {header}")
            }
            Scope::Nothing => "no line".to_owned(),
        }
    }
}

/// One logical line of the tokenizer.
struct Statement {
    first: usize,
    last: usize,
    import: bool,
    decorator: bool,
}

pub fn parse(source: &ParsedSource, module: &str, is_package: bool) -> Vec<Suppression> {
    let tokens = source.parsed.tokens();
    let mut statements: Vec<Statement> = Vec::new();
    let mut start: Option<(usize, TokenKind)> = None;
    for token in tokens {
        let kind = token.kind();
        if kind == TokenKind::Newline {
            if let Some((first, opening)) = start.take() {
                let (last, _) = source.text.position(usize::from(token.start()));
                statements.push(Statement {
                    first,
                    last,
                    import: matches!(opening, TokenKind::From | TokenKind::Import),
                    decorator: opening == TokenKind::At,
                });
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
            start = Some((line, kind));
        }
    }
    let lines = Lines {
        source,
        statements: &statements,
        names: import_names(source, module, is_package),
    };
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
        // After another comment on the line, such as a file's `noqa`, it belongs to that one.
        let alone = before.trim().is_empty()
            && captures
                .get(0)
                .is_some_and(|directive| directive.start() == 0);
        let kind = match &captures["kind"] {
            "ignore-file" => Kind::File,
            "ignore-next" => Kind::Next,
            _ => Kind::Ignore,
        };
        let (scope, near) = match kind {
            Kind::Ignore | Kind::Next if alone => lines.below(line),
            Kind::Ignore => match lines.containing(line) {
                Some(statement) => (
                    lines.beside(line, before),
                    Some((statement.first, statement.last)),
                ),
                // After a comment between statements it covers only that line.
                None => (
                    Scope::Lines(line, line),
                    lines.after(line).map(|statement| lines.unit(statement)),
                ),
            },
            Kind::Next | Kind::File => (Scope::Nothing, None),
        };
        let byte_column = column + captures.get(0).map_or(0, |found| found.start());
        let line_start = offset - column;
        found.push(Suppression {
            line,
            column: source.text.text[line_start..line_start + byte_column]
                .chars()
                .count(),
            byte_column,
            kind,
            alone,
            selector,
            rule: None,
            reason,
            scope,
            near,
        });
    }
    found
}

/// Where the statements of a source are, for placing its directives.
struct Lines<'a> {
    source: &'a ParsedSource,
    statements: &'a [Statement],
    /// The names each import lists, by line, with the import's first line.
    names: HashMap<usize, (usize, Vec<String>)>,
}

impl Lines<'_> {
    fn containing(&self, line: usize) -> Option<&Statement> {
        self.statements
            .iter()
            .find(|statement| statement.first <= line && line <= statement.last)
    }

    /// The first statement after `line`.
    fn after(&self, line: usize) -> Option<&Statement> {
        self.statements
            .iter()
            .find(|statement| statement.first > line)
    }

    /// What an `ignore` on `line` covers; `before` is the text before it.
    ///
    /// It covers its whole statement, except inside a multiline import: there a
    /// directive beside names stays with them.
    fn beside(&self, line: usize, before: &str) -> Scope {
        let Some(statement) = self.containing(line) else {
            return Scope::Lines(line, line);
        };
        let closing = line == statement.last && before.trim_start().starts_with([')', ']', '}']);
        if !statement.import || line == statement.first || closing {
            return Scope::Lines(statement.first, statement.last);
        }
        if before.trim().is_empty() {
            return Scope::Lines(line, line);
        }
        let names = self
            .names
            .get(&line)
            .filter(|(header, _)| *header == statement.first)
            .map(|(_, names)| names.clone())
            .unwrap_or_default();
        Scope::ImportNames {
            line,
            header: statement.first,
            names,
        }
    }

    /// What a directive on its own `line` covers: what one beside the next line of
    /// code would cover, and from a decorator to the definition's header.
    ///
    /// Comment lines may stand between them, so directives for several rules
    /// stack; a blank line or the end of the file leaves the directive nothing.
    /// Inside a statement that is no import it covers the whole statement.
    fn below(&self, line: usize) -> (Scope, Option<(usize, usize)>) {
        if let Some(statement) = self.containing(line).filter(|item| !item.import) {
            let lines = (statement.first, statement.last);
            return (Scope::Lines(lines.0, lines.1), Some(lines));
        }
        let text = &self.source.text;
        let mut target = line + 1;
        loop {
            if target > text.line_count() {
                return (Scope::Nothing, None);
            }
            let content = text.line(target).trim();
            if content.is_empty() {
                let near = self.after(line).map(|statement| self.unit(statement));
                return (Scope::Nothing, near);
            }
            if !content.starts_with('#') {
                break;
            }
            target += 1;
        }
        match self.containing(target) {
            Some(statement) if statement.first == target && statement.decorator => {
                let (first, last) = self.unit(statement);
                (Scope::Lines(first, last), Some((first, last)))
            }
            Some(statement) => {
                let before = text.line(target);
                (
                    self.beside(target, before),
                    Some((statement.first, statement.last)),
                )
            }
            None => (Scope::Lines(target, target), Some((target, target))),
        }
    }

    /// The lines of `statement`, and for a decorator those up to the header of
    /// the definition it decorates.
    fn unit(&self, statement: &Statement) -> (usize, usize) {
        let mut last = statement.last;
        if statement.decorator {
            for following in self
                .statements
                .iter()
                .skip_while(|item| item.first <= statement.first)
            {
                last = following.last;
                if !following.decorator {
                    break;
                }
            }
        }
        (statement.first, last)
    }
}

/// The fully qualified names each import lists, by the line of the name, with
/// the line of the import that lists them.
fn import_names(
    source: &ParsedSource,
    module: &str,
    is_package: bool,
) -> HashMap<usize, (usize, Vec<String>)> {
    let mut names: HashMap<usize, (usize, Vec<String>)> = HashMap::new();
    for node in tree_nodes(source.module()) {
        let TreeNode::Statement(statement) = node else {
            continue;
        };
        let (header, listed): (usize, Vec<(&ruff_python_ast::Alias, String)>) = match statement {
            Stmt::Import(node) => (
                source.text.line_at(usize::from(node.start())),
                node.names
                    .iter()
                    .map(|alias| (alias, alias.name.to_string()))
                    .collect(),
            ),
            Stmt::ImportFrom(node) => {
                let base = resolve_relative(
                    module,
                    is_package,
                    node.level,
                    node.module.as_ref().map(|name| name.as_str()),
                );
                (
                    source.text.line_at(usize::from(node.start())),
                    node.names
                        .iter()
                        .map(|alias| {
                            let name = if base.is_empty() {
                                alias.name.to_string()
                            } else {
                                format!("{base}.{}", alias.name)
                            };
                            (alias, name)
                        })
                        .collect(),
                )
            }
            _ => continue,
        };
        for (alias, name) in listed {
            let line = source.text.line_at(usize::from(alias.start()));
            names
                .entry(line)
                .or_insert_with(|| (header, Vec::new()))
                .1
                .push(name);
        }
    }
    names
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

/// Replace the retired `ignore-next` by `ignore`, which covers the same statement.
pub fn retired_edit(text: &SourceText, suppression: &Suppression) -> Option<Value> {
    let start = text.line_start(suppression.line) + suppression.byte_column;
    let captures = DIRECTIVE_AT.captures(text.text.get(start..)?)?;
    let kind = captures.name("kind")?;
    Some(text.edit(start + kind.start(), start + kind.end(), "ignore"))
}

/// The directive at the start of a string, as `re.match` at a column finds it.
static DIRECTIVE_AT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!("^(?:{})", DIRECTIVE.as_str())).expect("the directive pattern is valid")
});
