//! Match plans against borrowed facts. No parser, paths or SDK concepts here.
use super::plan::Query;
use super::words::{Subject, Words};
use std::ops::Range;

pub enum Fact<'a> {
    Comment(&'a str),
    Words(&'a Words),
    Class {
        name: &'a str,
        async_methods: &'a [&'a str],
    },
    Call(&'a str),
    Package {
        has_file: &'a dyn Fn(&str) -> bool,
    },
}

pub struct Hit {
    pub message: String,
    pub evidence: &'static str,
    pub value: String,
    /// Byte offsets within a literal, before mapping it back to source.
    pub span: Option<Range<usize>>,
}

impl Hit {
    fn new(message: String, evidence: &'static str, value: &str) -> Self {
        Self {
            message,
            evidence,
            value: value.to_owned(),
            span: None,
        }
    }
}

impl Query {
    pub fn evaluate(&self, fact: &Fact<'_>) -> Option<Hit> {
        match (self, fact) {
            (Self::Words(subject, words), Fact::Words(parts)) => {
                let (term, span) = words.find(parts)?;
                let mut hit = Hit::new(
                    format!("Forbidden word '{term}' in {}", subject.label()),
                    "vocabulary_term",
                    term,
                );
                if *subject == Subject::String {
                    hit.span = Some(span);
                }
                Some(hit)
            }
            (Self::CommentWords(words), Fact::Comment(text)) => {
                let word = text
                    .split(|c: char| !c.is_alphanumeric() && c != '_')
                    .find(|token| !token.is_empty() && words.contains(&token.to_lowercase()))?;
                Some(Hit::new(format!("Comment contains '{word}'"), "word", word))
            }
            (
                Self::Class {
                    names,
                    required_async_method,
                },
                Fact::Class {
                    name,
                    async_methods,
                },
            ) if names.matches(name) => match required_async_method {
                Some(method) if async_methods.contains(&method.as_str()) => None,
                Some(method) => Some(Hit::new(
                    format!("{name} must define async def {method}"),
                    "async_method",
                    method,
                )),
                None => Some(Hit::new(
                    format!("Forbidden class name {name}"),
                    "class",
                    name,
                )),
            },
            (Self::ImportedCall(target), Fact::Call(name)) if target == name => {
                Some(Hit::new(format!("Forbidden call to {name}"), "call", name))
            }
            (Self::PackageFiles(files), Fact::Package { has_file }) => {
                let missing = files
                    .iter()
                    .filter(|file| !has_file(file))
                    .cloned()
                    .collect::<Vec<_>>();
                if missing.is_empty() {
                    return None;
                }
                let list = missing.join(", ");
                Some(Hit::new(
                    format!("Missing package files: {list}"),
                    "missing_files",
                    &list,
                ))
            }
            _ => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::checker::project_rules::plan::Names;

    #[test]
    fn evaluate_without_python_or_a_source_tree() {
        let query = Query::Class {
            names: Names::Suffix(vec!["Handler".into()]),
            required_async_method: Some("handle".into()),
        };
        let class = |name, async_methods| {
            query.evaluate(&Fact::Class {
                name,
                async_methods,
            })
        };
        assert!(class("OrderHandler", &["other"]).is_some());
        assert!(class("OrderHandler", &["handle"]).is_none());
        assert!(class("Other", &[]).is_none());
    }
}
