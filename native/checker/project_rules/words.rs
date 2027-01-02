//! Split source text and configured terms at the same word boundaries.
use std::collections::HashMap;
use std::ops::Range;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Subject {
    Identifier,
    Module,
    String,
}

impl Subject {
    pub fn label(self) -> &'static str {
        match self {
            Self::Identifier => "identifier",
            Self::Module => "module path",
            Self::String => "string literal",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Term {
    index: usize,
    rest: Vec<String>,
}

/// Index the first word once per declaration. Keep the original spelling for reports.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Vocabulary {
    pub terms: Vec<String>,
    first: HashMap<String, Vec<Term>>,
}

impl Vocabulary {
    pub fn new(terms: &[&str]) -> Result<Self, String> {
        let mut first = HashMap::<_, Vec<_>>::new();
        let mut words = Words::default();
        for (index, &term) in terms.iter().enumerate() {
            words.split(term);
            let parts = &words.parts;
            if parts.is_empty()
                || !term
                    .chars()
                    .all(|c| c.is_alphanumeric() || matches!(c, '_' | '-' | ' '))
            {
                return Err(format!(
                    "expected a word or compound such as 'held_symbols', got {term:?}"
                ));
            }
            first
                .entry(words.text(&parts[0]).to_owned())
                .or_default()
                .push(Term {
                    index,
                    rest: parts[1..]
                        .iter()
                        .map(|p| words.text(p).to_owned())
                        .collect(),
                });
        }
        Ok(Self {
            terms: terms.iter().map(|s| (*s).to_owned()).collect(),
            first,
        })
    }

    pub fn find(&self, words: &Words) -> Option<(&str, Range<usize>)> {
        let parts = &words.parts;
        for (i, part) in parts.iter().enumerate() {
            let Some(candidates) = self.first.get(words.text(part)) else {
                continue;
            };
            for candidate in candidates {
                let last = i + candidate.rest.len();
                if last < parts.len()
                    && candidate
                        .rest
                        .iter()
                        .zip(&parts[i + 1..])
                        .all(|(word, next)| word == words.text(next))
                {
                    return Some((
                        &self.terms[candidate.index],
                        part.source.start..parts[last].source.end,
                    ));
                }
            }
        }
        None
    }
}

struct Part {
    source: Range<usize>,
    lower: Range<usize>,
}

/// A long prompt needs two reusable buffers, with no allocation per word.
#[derive(Default)]
pub struct Words {
    lower: String,
    parts: Vec<Part>,
}

impl Words {
    pub fn iter(&self) -> impl Iterator<Item = &str> {
        self.parts.iter().map(|part| self.text(part))
    }

    fn text(&self, part: &Part) -> &str {
        &self.lower[part.lower.clone()]
    }

    pub fn split(&mut self, text: &str) -> &Self {
        self.lower.clear();
        self.parts.clear();
        let mut chars = text.char_indices().peekable();
        let mut previous = ' ';
        let mut start = 0;
        while let Some((index, c)) = chars.next() {
            let separator = !c.is_alphanumeric();
            // End an acronym before the capital that starts the next word (ETFQuery).
            let capital = c.is_uppercase()
                && (previous.is_lowercase()
                    || previous.is_uppercase()
                        && chars.peek().is_some_and(|(_, next)| next.is_lowercase()));
            if separator || capital {
                if index > start {
                    self.push(text, start..index);
                }
                start = if separator {
                    index + c.len_utf8()
                } else {
                    index
                };
            }
            previous = c;
        }
        if start < text.len() {
            self.push(text, start..text.len());
        }
        self
    }

    fn push(&mut self, text: &str, source: Range<usize>) {
        let value = &text[source.clone()];
        let start = self.lower.len();
        if value.is_ascii() {
            self.lower.push_str(value);
            self.lower[start..].make_ascii_lowercase();
        } else {
            self.lower
                .extend(value.chars().flat_map(char::to_lowercase));
        }
        self.parts.push(Part {
            source,
            lower: start..self.lower.len(),
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_adjacent_words_and_preserves_source_byte_ranges() {
        let terms =
            Vocabulary::new(&["held_symbols", "held_values", "etf", "stock", "öl"]).unwrap();
        let mut words = Words::default();
        for (source, expected) in [
            ("hasHeldSymbols", "HeldSymbols"),
            ("held values", "held values"),
            ("newETFQuery", "ETF"),
            ("ÖlPreis", "Öl"),
            ("💡 STOCK!", "STOCK"),
            ("held_other_held_symbols", "held_symbols"),
        ] {
            let (_, span) = terms.find(words.split(source)).unwrap();
            assert_eq!(&source[span], expected);
        }
        for source in ["stockholm", "held", "symbols", "heldOtherSymbols", "etfs"] {
            assert!(terms.find(words.split(source)).is_none());
        }
    }
}
