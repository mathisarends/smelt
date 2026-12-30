//! Word budgets: how far a text exceeds its limit, in steps compared across revisions.
use pulldown_cmark::{Event, Options, Parser, Tag};

/// The Markdown syntax the document rules read. Front matter is no code block.
pub const MARKDOWN: Options = Options::ENABLE_TABLES
    .union(Options::ENABLE_YAML_STYLE_METADATA_BLOCKS)
    .union(Options::ENABLE_PLUSES_DELIMITED_METADATA_BLOCKS);

pub const STEP: usize = 50;

/// The whitespace-separated words of `text`.
pub fn count(text: &str) -> u64 {
    u64::try_from(text.split_whitespace().count()).unwrap_or(u64::MAX)
}

/// The words of a Markdown text outside its code blocks. A table counts the
/// words in its cells.
pub fn count_prose(text: &str) -> u64 {
    let mut total = 0;
    let mut position = 0;
    for (event, range) in Parser::new_ext(text, MARKDOWN).into_offset_iter() {
        let inside = match event {
            Event::Start(Tag::CodeBlock(_)) => 0,
            Event::Start(Tag::Table(_)) => cell_words(&text[range.clone()]),
            _ => continue,
        };
        total += count(&text[position..range.start]) + inside;
        position = range.end;
    }
    total + count(&text[position..])
}

/// The words of a table without the pipes and rules that draw it.
fn cell_words(table: &str) -> u64 {
    let words = table
        .split_whitespace()
        .filter(|word| word.chars().any(char::is_alphanumeric));
    u64::try_from(words.count()).unwrap_or(u64::MAX)
}

/// The steps by which `words` exceeds `maximum`, one per started `step` words.
///
/// Changed checks compare each step on its own, so a text that is
/// already over its budget is reported again once it grows into the next step.
pub fn overrun(words: u64, maximum: u64, step: usize) -> Vec<u64> {
    (0..words.saturating_sub(maximum)).step_by(step).collect()
}

#[cfg(test)]
mod tests {
    use super::{count_prose, overrun};

    #[test]
    fn every_started_step_over_the_budget_counts() {
        assert!(overrun(10, 10, 5).is_empty());
        assert_eq!(overrun(11, 10, 5), [0]);
        assert_eq!(overrun(15, 10, 5), [0]);
        assert_eq!(overrun(16, 10, 5), [0, 5]);
    }

    #[test]
    fn code_blocks_do_not_count() {
        let text = "---\ntitle: x\n---\none `two` three\n\n```sh\na b c\n```\n\nfour\n\n    d e f\n\n- five\n\n  ~~~\n  g h\n  ~~~\n";
        // Front matter counts 4, the prose 5 and the list marker 1.
        assert_eq!(count_prose(text), 10);
        assert_eq!(count_prose("one two"), 2);
    }

    #[test]
    fn a_table_counts_the_words_in_its_cells() {
        let text = "one two\n\n| a | b |\n| --- | --- |\n| c d | e |\n\nthree\n";
        assert_eq!(count_prose(text), 8);
    }
}
