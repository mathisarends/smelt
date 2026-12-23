//! Source edits that rule fixes share: lines, name uses and imports.
use super::dump::joined_constants;
use super::import_blocks::sorted_place;
use crate::checker::source::{ParsedSource, SourceText};
use regex::Regex;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Alias, Expr, ModModule, Stmt, StmtImportFrom};
use ruff_text_size::{Ranged, TextRange};
use serde_json::{Value, json};
use std::sync::LazyLock;

static WORD: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[\p{L}\p{N}_]$").expect("the word class is valid"));

// The module between `from` and `import`; continuation lines are not matched.
static FROM_IMPORT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^from[ \t]+(?P<module>\.*[\p{L}\p{N}_.]*)[ \t]+import")
        .expect("the from-import pattern is valid")
});

/// Replace the module of the from-import at `start`, spelled `current`.
pub fn rewrite_from_module(
    text: &SourceText,
    start: usize,
    current: &str,
    spelling: &str,
) -> Option<Value> {
    let tail = &text.text[start..];
    let captures = FROM_IMPORT.captures(tail)?;
    let module = captures.name("module")?;
    let end = captures.get(0)?.end();
    (module.as_str() == current && is_word_boundary(Some('t'), tail[end..].chars().next()))
        .then(|| text.edit(start + module.start(), start + module.end(), spelling))
}

/// A `Fix` as JSON.
pub fn fix(applicability: &str, description: &str, edits: Vec<Value>) -> Value {
    json!({
        "applicability": applicability,
        "description": description,
        "edits": edits,
    })
}

/// `str.splitlines`, with the line ends when `keep_ends` is set.
pub fn python_lines(text: &str, keep_ends: bool) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut start = 0;
    let mut characters = text.char_indices().peekable();
    while let Some((index, character)) = characters.next() {
        if !matches!(
            character,
            '\n' | '\r'
                | '\x0b'
                | '\x0c'
                | '\x1c'
                | '\x1d'
                | '\x1e'
                | '\u{85}'
                | '\u{2028}'
                | '\u{2029}'
        ) {
            continue;
        }
        let mut end = index + character.len_utf8();
        if character == '\r' && characters.peek().is_some_and(|(_, next)| *next == '\n') {
            characters.next();
            end += 1;
        }
        lines.push(&text[start..if keep_ends { end } else { index }]);
        start = end;
    }
    if start < text.len() {
        lines.push(&text[start..]);
    }
    lines
}

/// The edit turning `text` into `after`, widened to whole lines, as
/// `TextEdit.between(..., whole_lines=True)` computes it.
pub fn whole_line_edit(text: &SourceText, after: &str) -> Value {
    let before = text.text.as_bytes();
    let changed = after.as_bytes();
    let limit = before.len().min(changed.len());
    let prefix = before
        .iter()
        .zip(changed)
        .take_while(|(left, right)| left == right)
        .count();
    let mut suffix = before
        .iter()
        .rev()
        .zip(changed.iter().rev())
        .take(limit - prefix)
        .take_while(|(left, right)| left == right)
        .count();
    let start = text.text[..prefix].rfind('\n').map_or(0, |index| index + 1);
    let stop = before.len() - suffix;
    if stop > 0 && before[stop - 1] != b'\n' {
        suffix = text.text[stop..]
            .find('\n')
            .map_or(0, |index| before.len() - (stop + index) - 1);
    }
    text.edit(
        start,
        before.len() - suffix,
        &after[start..changed.len() - suffix],
    )
}

/// `str.isspace` for one character, which also covers U+001C to U+001F.
pub fn is_python_space(character: char) -> bool {
    character.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&character)
}

/// `str.strip()`.
pub fn python_strip(text: &str) -> &str {
    text.trim_matches(is_python_space)
}

/// Whether `re`'s `\w` matches `character`.
pub fn is_word(character: char) -> bool {
    if character.is_ascii() {
        return character.is_ascii_alphanumeric() || character == '_';
    }
    WORD.is_match(character.encode_utf8(&mut [0; 4]))
}

/// Whether `\b` holds between the two characters around a position.
pub fn is_word_boundary(before: Option<char>, after: Option<char>) -> bool {
    before.is_some_and(is_word) != after.is_some_and(is_word)
}

/// `re.search(rf"\b{re.escape(word)}\b", text)`.
fn contains_word(text: &str, word: &str) -> bool {
    let (Some(first), Some(last)) = (word.chars().next(), word.chars().next_back()) else {
        return false;
    };
    let mut from = 0;
    while let Some(found) = text[from..].find(word) {
        let start = from + found;
        let end = start + word.len();
        if is_word_boundary(text[..start].chars().next_back(), Some(first))
            && is_word_boundary(Some(last), text[end..].chars().next())
        {
            return true;
        }
        from = start + first.len_utf8();
    }
    false
}

/// A subtree a name search leaves out.
#[derive(Clone, Copy)]
pub enum Skipped<'a> {
    Statement(&'a Stmt),
    Expression(&'a Expr),
}

/// Whether `name` is read anywhere outside `ignore`, also inside strings.
pub fn name_used(parsed: &ParsedSource, name: &str, ignore: &[Skipped<'_>]) -> bool {
    let mut search = NameSearch {
        source: parsed.text.text.as_str(),
        name,
        ignore,
        found: false,
    };
    search.visit_body(&parsed.module().body);
    search.found
}

struct NameSearch<'b, 'c> {
    source: &'b str,
    name: &'b str,
    ignore: &'b [Skipped<'c>],
    found: bool,
}

impl NameSearch<'_, '_> {
    fn skips_statement(&self, statement: &Stmt) -> bool {
        self.ignore
            .iter()
            .any(|item| matches!(item, Skipped::Statement(node) if std::ptr::eq(*node, statement)))
    }

    fn skips_expression(&self, expression: &Expr) -> bool {
        self.ignore.iter().any(
            |item| matches!(item, Skipped::Expression(node) if std::ptr::eq(*node, expression)),
        )
    }
}

impl<'a> Visitor<'a> for NameSearch<'_, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if self.found || self.skips_statement(statement) {
            return;
        }
        let names = match statement {
            Stmt::Global(node) => node.names.as_slice(),
            Stmt::Nonlocal(node) => node.names.as_slice(),
            _ => &[],
        };
        if names.iter().any(|item| item.as_str() == self.name) {
            self.found = true;
            return;
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if self.found || self.skips_expression(expression) {
            return;
        }
        self.found = match expression {
            Expr::Name(node) => node.id.as_str() == self.name,
            Expr::StringLiteral(node) => contains_word(node.value.to_str(), self.name),
            Expr::FString(_) | Expr::TString(_) => joined_constants(self.source, expression)
                .iter()
                .any(|constant| contains_word(constant, self.name)),
            _ => false,
        };
        if !self.found {
            visitor::walk_expr(self, expression);
        }
    }
}

fn aliases_of(statement: &Stmt) -> &[Alias] {
    match statement {
        Stmt::Import(node) => &node.names,
        Stmt::ImportFrom(node) => &node.names,
        _ => &[],
    }
}

/// The module-level import statement and alias that bind `local`.
pub fn top_level_import<'a>(module: &'a ModModule, local: &str) -> Option<(&'a Stmt, &'a Alias)> {
    for statement in &module.body {
        for alias in aliases_of(statement) {
            let bound = match &alias.asname {
                Some(name) => name.as_str(),
                None => alias.name.split('.').next().unwrap_or_default(),
            };
            if bound == local {
                return Some((statement, alias));
            }
        }
    }
    None
}

/// Extend a module-level `from module import ...` or add one after the imports.
pub fn add_from_import(parsed: &ParsedSource, target: &str, name: &str) -> Value {
    let text = &parsed.text;
    let mut adjacent = parsed
        .module()
        .body
        .iter()
        .map(|statement| extendable_import(statement, target))
        .skip_while(Option::is_none)
        .map_while(|import| import);
    if let Some(first) = adjacent.next() {
        // Ruff gives every alias a statement of its own, next to the plain names.
        let plain = std::iter::once(first)
            .chain(adjacent)
            .find(|import| import.names.iter().all(|alias| alias.asname.is_none()));
        return add_name(text, plain.unwrap_or(first), name);
    }
    let statement = format!("from {target} import {name}");
    insert_import(parsed, target, &statement)
}

/// The statement as an absolute `from target import ...` that lists its names.
fn extendable_import<'a>(statement: &'a Stmt, target: &str) -> Option<&'a StmtImportFrom> {
    let Stmt::ImportFrom(node) = statement else {
        return None;
    };
    (node.level == 0
        && node
            .module
            .as_ref()
            .is_some_and(|item| item.as_str() == target)
        && node.names[0].name.as_str() != "*")
        .then_some(node)
}

/// Add `name` at its place when the import is sorted like Ruff's `I001`, else at the end.
///
/// The edit only inserts, so aliases, comments and trailing commas keep their text.
fn add_name(text: &SourceText, import: &StmtImportFrom, name: &str) -> Value {
    let names = &import.names;
    let index = if names.is_sorted_by_key(|alias| import_order(&alias.name)) {
        names.partition_point(|alias| import_order(&alias.name) < import_order(name))
    } else {
        names.len()
    };
    // A backslash continuation cannot take a line of its own.
    let parenthesized =
        text.text[usize::from(import.start())..usize::from(names[0].start())].contains('(');
    let indentation = |alias: &Alias| {
        let start = usize::from(alias.start());
        let before = &text.text[text.line_start(text.line_at(start))..start];
        (parenthesized && python_strip(before).is_empty()).then_some(before)
    };
    if let Some(next) = names.get(index)
        && let Some(indent) = indentation(next)
    {
        // Comments above a name belong to it.
        let offset = text.block_start(usize::from(next.start()));
        return text.insert(offset, &format!("{indent}{name},\n"));
    }
    let Some(previous) = index.checked_sub(1).map(|index| &names[index]) else {
        return text.insert(usize::from(names[0].start()), &format!("{name}, "));
    };
    let end = usize::from(previous.end());
    let line_end = text.line_end_at(end);
    let rest = text.text[end..line_end].split('#').next();
    if index == names.len()
        && let Some(indent) = indentation(previous)
        && rest.is_some_and(|rest| python_strip(rest) == ",")
    {
        return text.insert(line_end, &format!("{indent}{name},\n"));
    }
    text.insert(end, &format!(", {name}"))
}

/// The place of an imported name in Ruff's default order: constants, classes, other names.
fn import_order(name: &str) -> (u8, String, &str) {
    let constant = name.chars().count() > 1
        && name.chars().any(char::is_uppercase)
        && !name.chars().any(char::is_lowercase);
    let kind = if constant {
        0
    } else if name.starts_with(char::is_uppercase) {
        1
    } else {
        2
    };
    (kind, name.to_lowercase(), name)
}

/// Add `import module` to the module-level imports.
pub fn add_import(parsed: &ParsedSource, module: &str) -> Value {
    insert_import(parsed, module, &format!("import {module}"))
}

/// Add the whole line `statement`, which imports `module` or names from it.
///
/// It goes to its place when the imports are sorted like Ruff's `I001`, else after them.
fn insert_import(parsed: &ParsedSource, module: &str, statement: &str) -> Value {
    let text = &parsed.text;
    if let Some(place) = sorted_place(parsed, module, statement.starts_with("from ")) {
        let before = if place.blank_before { "\n" } else { "" };
        let after = if place.blank_after {
            "\n"
        } else {
            gap_after(parsed, place.offset)
        };
        return text.insert_line(place.offset, &format!("{before}{statement}{after}"));
    }
    let offset = if module == "__future__" {
        future_insertion(parsed)
    } else {
        import_insertion(parsed)
    };
    let gap = gap_after(parsed, offset);
    text.insert_line(offset, &format!("{statement}{gap}"))
}

/// The blank lines between a new import at `offset` and code that follows directly.
fn gap_after(parsed: &ParsedSource, offset: usize) -> &'static str {
    let rest = &parsed.text.text[offset..];
    let following = rest.split('\n').next().unwrap_or_default();
    if python_strip(following).is_empty()
        || following.starts_with("import ")
        || following.starts_with("from ")
    {
        return "";
    }
    let next = parsed
        .module()
        .body
        .iter()
        .find(|item| usize::from(item.start()) >= offset);
    match next {
        Some(Stmt::FunctionDef(_) | Stmt::ClassDef(_)) => "\n\n",
        _ => "\n",
    }
}

/// Drop `aliases`, or the whole statement when none remain.
///
/// Only statements that fill their lines are removed whole, so no block is left
/// empty. Comments between aliases would be lost, so they leave the import.
pub fn remove_aliases(text: &SourceText, statement: &Stmt, aliases: &[&Alias]) -> Option<Value> {
    let names = aliases_of(statement);
    let kept: Vec<&Alias> = names
        .iter()
        .filter(|alias| !aliases.iter().any(|item| std::ptr::eq(*item, *alias)))
        .collect();
    if kept.is_empty() {
        return text
            .stands_alone(statement.range())
            .then(|| text.delete_lines(statement.range()));
    }
    let start = usize::from(names.first()?.start());
    let end = usize::from(names.last()?.end());
    if text.text[start..end].contains('#') || kept.len() == names.len() {
        return None;
    }
    let listed: Vec<&str> = kept
        .iter()
        .map(|alias| text.segment(alias.range()))
        .collect();
    Some(text.edit(start, end, &listed.join(", ")))
}

/// Where a new import line goes: after the leading imports or the docstring.
pub fn import_insertion(parsed: &ParsedSource) -> usize {
    let text = &parsed.text;
    let body = &parsed.module().body;
    let mut anchor = None;
    for (index, statement) in body.iter().enumerate() {
        if (index == 0 && is_docstring(statement))
            || matches!(statement, Stmt::Import(_) | Stmt::ImportFrom(_))
        {
            anchor = Some(statement);
        } else if !guarded_imports(statement) {
            break;
        }
    }
    if let Some(anchor) = anchor {
        return text.line_end(text.line_at(usize::from(anchor.end())));
    }
    body.first()
        .map_or(text.text.len(), |first| first_line(parsed, first))
}

/// Where a future import goes: directly after the docstring, before any code.
fn future_insertion(parsed: &ParsedSource) -> usize {
    let text = &parsed.text;
    match parsed.module().body.first() {
        Some(first) if is_docstring(first) => text.line_end(text.line_at(usize::from(first.end()))),
        Some(first) => first_line(parsed, first),
        None => 0,
    }
}

fn first_line(parsed: &ParsedSource, statement: &Stmt) -> usize {
    let text = &parsed.text;
    text.line_start(text.line_at(usize::from(parsed.statement_start(statement))))
}

pub fn is_docstring(statement: &Stmt) -> bool {
    matches!(statement, Stmt::Expr(node) if node.value.is_string_literal_expr())
}

/// Whether a statement only imports, possibly inside `if` or `try` blocks.
pub fn guarded_imports(statement: &Stmt) -> bool {
    match statement {
        Stmt::If(node) => node
            .body
            .iter()
            .chain(
                node.elif_else_clauses
                    .iter()
                    .flat_map(|clause| &clause.body),
            )
            .all(guarded_imports),
        Stmt::Try(node) if !node.is_star => {
            node.body
                .iter()
                .chain(&node.orelse)
                .chain(&node.finalbody)
                .all(guarded_imports)
                && node.handlers.iter().all(|handler| {
                    let handler = handler
                        .as_except_handler()
                        .expect("a handler is an except clause");
                    handler
                        .body
                        .iter()
                        .all(|item| guarded_imports(item) || matches!(item, Stmt::Pass(_)))
                })
        }
        Stmt::Import(_) | Stmt::ImportFrom(_) => true,
        _ => false,
    }
}

impl SourceText {
    pub fn segment(&self, range: TextRange) -> &str {
        &self.text[usize::from(range.start())..usize::from(range.end())]
    }

    pub fn replace(&self, range: TextRange, replacement: &str) -> Value {
        self.edit(
            usize::from(range.start()),
            usize::from(range.end()),
            replacement,
        )
    }

    pub fn insert(&self, offset: usize, insertion: &str) -> Value {
        self.edit(offset, offset, insertion)
    }

    /// Insert `line` as a whole line at `offset`, the start of a line.
    pub fn insert_line(&self, offset: usize, line: &str) -> Value {
        let ends_line = self.text.is_empty() || self.text.ends_with('\n');
        let lead = if offset == self.text.len() && !ends_line {
            "\n"
        } else {
            ""
        };
        self.insert(offset, &format!("{lead}{line}\n"))
    }

    /// Whether a statement fills its lines, with at most a trailing comment.
    pub fn stands_alone(&self, range: TextRange) -> bool {
        let start = usize::from(range.start());
        let end = usize::from(range.end());
        let before = &self.text[self.line_start(self.line_at(start))..start];
        let after = python_strip(&self.text[end..self.line_end(self.line_at(end))]);
        python_strip(before).is_empty() && (after.is_empty() || after.starts_with('#'))
    }

    /// The end of the line that contains `offset`, its newline included.
    pub fn line_end_at(&self, offset: usize) -> usize {
        self.line_end(self.line_at(offset))
    }

    /// The start of the line at `offset`, with comment lines directly above.
    pub fn block_start(&self, offset: usize) -> usize {
        let mut start = self.line_start(self.line_at(offset));
        while start > 0 {
            let previous = self.line_start(self.line_at(start - 1));
            if !self.text[previous..start]
                .trim_start_matches(is_python_space)
                .starts_with('#')
            {
                break;
            }
            start = previous;
        }
        start
    }

    /// Remove the whole lines `range` occupies, the last newline included.
    pub fn delete_lines(&self, range: TextRange) -> Value {
        let start = self.line_start(self.line_at(usize::from(range.start())));
        let end = self.line_end(self.line_at(usize::from(range.end())));
        self.edit(start, end, "")
    }
}
