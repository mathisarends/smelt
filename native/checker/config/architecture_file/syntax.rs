//! Line grammar. Keep row locations until after semantic checks and expansion.
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy, Debug)]
pub(super) struct Line<'a> {
    pub number: usize,
    pub column: usize,
    pub text: &'a str,
}

impl<'a> Line<'a> {
    fn new(index: usize, line: &'a str) -> Self {
        let text = line.split('#').next().unwrap_or_default().trim();
        Self {
            number: index + 1,
            column: line.chars().take_while(|c| c.is_whitespace()).count() + 1,
            text,
        }
    }

    pub fn error(self, message: impl std::fmt::Display) -> String {
        format!("{}:{}: {message}", self.number, self.column)
    }

    fn parts(self, separator: &str) -> Result<(&'a str, &'a str), String> {
        if let Some((left, right)) = self.text.split_once(separator)
            && !left.trim().is_empty()
            && !right.trim().is_empty()
            && !right.contains(separator)
        {
            return Ok((left.trim(), right.trim()));
        }
        Err(self.error(format!("expected one source {separator} targets")))
    }
}

#[derive(Debug)]
pub(super) struct Row<'a> {
    pub line: Line<'a>,
    pub key: &'a str,
    pub targets: Vec<&'a str>,
}

impl<'a> Row<'a> {
    fn parse(block: &str, line: Line<'a>) -> Result<Self, String> {
        let separator = match block {
            "composition" | "shared" | "wiring" => {
                return Ok(Self {
                    line,
                    key: line.text,
                    targets: vec![],
                });
            }
            "groups" => "=",
            _ => "->",
        };
        let (key, values) = line.parts(separator)?;
        let mut row = Self {
            line,
            key,
            targets: vec![],
        };
        if values != "[]" {
            row.add_targets(values, line)?;
        }
        Ok(row)
    }

    fn add_targets(&mut self, values: &'a str, line: Line<'_>) -> Result<(), String> {
        let mut seen: BTreeSet<_> = self.targets.iter().copied().collect();
        for name in values.split(',').map(str::trim) {
            if name.is_empty() || name == "[]" {
                return Err(line.error("expected a comma-separated list or [] on its own"));
            }
            if !seen.insert(name) {
                return Err(line.error(format!("duplicate target '{name}'")));
            }
            self.targets.push(name);
        }
        Ok(())
    }
}

#[derive(Debug)]
pub(super) struct Block<'a> {
    pub header: Line<'a>,
    pub rows: Vec<Row<'a>>,
    keys: BTreeSet<&'a str>,
    continuation: Option<Line<'a>>,
}

impl<'a> Block<'a> {
    fn push(&mut self, name: &str, mut line: Line<'a>) -> Result<(), String> {
        let extending = self.continuation.take().is_some();
        if let Some(text) = line.text.strip_suffix(',') {
            self.continuation = Some(line);
            line.text = text.trim_end();
        }
        if extending {
            let row = self.rows.last_mut().expect("a continuation follows a row");
            if line.column <= row.line.column || line.text.contains("->") || line.text.contains('=')
            {
                return Err(
                    line.error("indent the remaining targets after ',' or remove the comma")
                );
            }
            return row.add_targets(line.text, line);
        }
        let row = Row::parse(name, line)?;
        if self.continuation.is_some() && row.targets.is_empty() {
            return Err(line.error("only a non-empty list of targets can continue after ','"));
        }
        // An exception is keyed by both endpoints, checked after parsing.
        if name != "exceptions" && !self.keys.insert(row.key) {
            return Err(line.error(format!("duplicate {name} row for '{}'", row.key)));
        }
        self.rows.push(row);
        Ok(())
    }
}

#[derive(Default, Debug)]
pub(super) struct Document<'a> {
    pub options: BTreeMap<&'a str, Line<'a>>,
    pub blocks: BTreeMap<&'a str, Block<'a>>,
}

const BLOCKS: &[&str] = &[
    "layers",
    "groups",
    "between features",
    "dependencies",
    "exceptions",
    "external",
    "public",
    "required",
    "composition",
    "wiring",
    "shared",
];

impl<'a> Document<'a> {
    pub fn parse(text: &'a str) -> Result<Self, String> {
        let mut doc = Self::default();
        let mut current: Option<&str> = None;
        for (index, raw) in text.lines().enumerate() {
            let line = Line::new(index, raw);
            if line.text.is_empty() {
                continue;
            }
            if let Some(name) = current {
                if line.text == "}" {
                    current = None;
                } else if line.text.contains(['{', '}']) {
                    return Err(line.error("put each row and the closing brace on separate lines"));
                } else {
                    doc.blocks.get_mut(name).unwrap().push(name, line)?;
                }
            } else if let Some((name, rest)) = line.text.split_once('{') {
                let name = name.trim();
                if !BLOCKS.contains(&name) {
                    return Err(line.error(format!("unknown block '{name}'")));
                }
                if doc.blocks.contains_key(name) {
                    return Err(line.error(format!("duplicate '{name}' block")));
                }
                let mut block = Block {
                    header: line,
                    rows: vec![],
                    keys: BTreeSet::new(),
                    continuation: None,
                };
                if rest.trim().is_empty() {
                    current = Some(name);
                } else if let Some(row) = rest.strip_suffix('}') {
                    if !row.trim().is_empty() {
                        block.push(
                            name,
                            Line {
                                text: row.trim(),
                                ..line
                            },
                        )?;
                    }
                } else {
                    return Err(line.error("expected a new line after '{' or a closing '}'"));
                }
                doc.blocks.insert(name, block);
            } else {
                doc.option(line)?;
            }
        }
        if let Some(name) = current {
            return Err(doc.blocks[name]
                .header
                .error(format!("unclosed '{name}' block")));
        }
        if let Some(line) = doc.blocks.values().find_map(|block| block.continuation) {
            return Err(line.error("missing target after ','"));
        }
        Ok(doc)
    }

    fn option(&mut self, line: Line<'a>) -> Result<(), String> {
        let mut words = line.text.split_whitespace();
        let key = words.next().unwrap_or_default();
        if !matches!(key, "root" | "features" | "transitive") {
            return Err(line.error(format!("unknown declaration '{key}'")));
        }
        let value = words.next().unwrap_or_default();
        if value.is_empty() || words.next().is_some() {
            return Err(line.error(format!("expected one value after '{key}'")));
        }
        if self
            .options
            .insert(
                key,
                Line {
                    text: value,
                    ..line
                },
            )
            .is_some()
        {
            return Err(line.error(format!("duplicate '{key}' declaration")));
        }
        Ok(())
    }

    pub fn rows(&self, name: &str) -> &[Row<'a>] {
        self.blocks
            .get(name)
            .map_or(&[], |block| block.rows.as_slice())
    }

    pub fn layer(&self, name: &str, line: Line<'_>) -> Result<(), String> {
        if self
            .blocks
            .get("layers")
            .is_some_and(|block| block.keys.contains(name))
        {
            return Ok(());
        }
        Err(line.error(format!("unknown layer '{name}'")))
    }
}

pub(super) fn ident(name: &str) -> bool {
    name.starts_with(|c: char| c == '_' || c.is_ascii_alphabetic())
        && name.chars().all(|c| c == '_' || c.is_ascii_alphanumeric())
}

pub(super) fn dotted(name: &str) -> bool {
    name.split('.').all(ident)
}

pub(super) fn pattern(name: &str) -> bool {
    name.split('.')
        .all(|segment| segment == "*" || ident(segment))
}
