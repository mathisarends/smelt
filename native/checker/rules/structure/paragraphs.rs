//! Visible prose in CommonMark paragraphs and tight list items.
use super::{StructureContext, StructureFinding, words};
use crate::checker::vfs;
use pulldown_cmark::{Event, Options, Parser, Tag, TagEnd};
use serde_json::json;
use sha2::{Digest, Sha256};

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let Some(maximum) = context.max_paragraph_words else {
        return Vec::new();
    };
    let files = context.files;
    let mut found = Vec::new();
    for path in files.markdown_paths() {
        if let Ok(text) = vfs::read_to_string(&files.root.join(path)) {
            paragraphs(path, &text, maximum, &mut found);
        }
    }
    found
}

fn paragraphs(path: &str, text: &str, maximum: u64, found: &mut Vec<StructureFinding>) {
    let options = Options::ENABLE_TABLES
        | Options::ENABLE_YAML_STYLE_METADATA_BLOCKS
        | Options::ENABLE_PLUSES_DELIMITED_METADATA_BLOCKS;
    let lines: Vec<_> = text.match_indices('\n').map(|(index, _)| index).collect();
    let mut paragraph: Option<(usize, String)> = None;
    for (event, range) in Parser::new_ext(text, options).into_offset_iter() {
        match event {
            // Tight lists have no paragraph events. Finish the parent's text before
            // entering a nested block so a child is never counted twice.
            Event::Start(Tag::Paragraph | Tag::Item) => {
                if let Some((offset, prose)) = paragraph.take() {
                    record(path, &lines, offset, &prose, maximum, found);
                }
                paragraph = Some((range.start, String::new()));
            }
            Event::Start(
                Tag::List(_)
                | Tag::BlockQuote(_)
                | Tag::CodeBlock(_)
                | Tag::Heading { .. }
                | Tag::Table(_)
                | Tag::HtmlBlock
                | Tag::MetadataBlock(_),
            )
            | Event::End(TagEnd::Paragraph | TagEnd::Item)
            | Event::Rule => {
                if let Some((offset, prose)) = paragraph.take() {
                    record(path, &lines, offset, &prose, maximum, found);
                }
            }
            Event::Text(content) | Event::Code(content) => {
                if let Some((_, prose)) = &mut paragraph {
                    prose.push_str(&content);
                }
            }
            Event::HardBreak | Event::SoftBreak => {
                if let Some((_, prose)) = &mut paragraph {
                    prose.push(' ');
                }
            }
            _ => {}
        }
    }
}

fn record(
    path: &str,
    lines: &[usize],
    offset: usize,
    prose: &str,
    maximum: u64,
    found: &mut Vec<StructureFinding>,
) {
    let count = words::count(prose);
    if count <= maximum {
        return;
    }
    let line = lines.partition_point(|&start| start < offset) + 1;
    // A rewrap or an edit to a preceding paragraph preserves the finding identity.
    let normalized = prose.split_whitespace().collect::<Vec<_>>().join(" ");
    let key = format!("{:x}", Sha256::digest(normalized.as_bytes()));
    found.push(StructureFinding {
        path: path.to_owned(),
        position: Some((line, 1)),
        column_less: true,
        message: format!("This paragraph has {count} words, exceeding the {maximum}-word limit"),
        expected: json!({"words": count, "max_words": maximum, "paragraph_edges": [key]}),
        hint: "Cut repetition. Use a list for steps, a table for comparisons or an example for a complex condition.".to_owned(),
        ..StructureFinding::default()
    });
}
