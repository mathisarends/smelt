//! The contract between declaration frontends and the checker.
//! No Python syntax, file access or checker state crosses this boundary.
use super::words::{Subject, Vocabulary};
use crate::checker::patterns::{ModulePattern, is_within, is_within_pattern};
use crate::checker::settings::RuleDomain;
use std::collections::BTreeMap;

/// Packages can hold `*` for one whole segment.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Scope {
    pub layer: Option<String>,
    pub member: Option<String>,
    pub package: Option<String>,
    pub excluded: Vec<String>,
}

impl Scope {
    /// Resolve members by their discovered roots, including for planned modules.
    pub fn matches(
        &self,
        module: &str,
        layer: Option<&str>,
        members: &BTreeMap<String, Vec<String>>,
    ) -> bool {
        self.includes(module, layer, members)
            && !self
                .excluded
                .iter()
                .any(|package| is_within_pattern(module, package))
    }

    /// Which sources are eligible before any exclusions take effect.
    pub fn includes(
        &self,
        module: &str,
        layer: Option<&str>,
        members: &BTreeMap<String, Vec<String>>,
    ) -> bool {
        self.layer.as_deref().is_none_or(|name| Some(name) == layer)
            && self.member.as_ref().is_none_or(|member| {
                members
                    .get(member)
                    .is_some_and(|roots| roots.iter().any(|root| is_within(module, root)))
            })
            && self
                .package
                .as_deref()
                .is_none_or(|package| is_within_pattern(module, package))
    }

    pub fn describe(&self, mut subject: String) -> String {
        if let Some(layer) = &self.layer {
            subject.push_str(&format!(" in layer {layer}"));
        }
        if let Some(member) = &self.member {
            subject.push_str(&format!(" in workspace member {member}"));
        }
        if let Some(package) = &self.package {
            subject.push_str(&format!(" in package {package}"));
        }
        if !self.excluded.is_empty() {
            subject.push_str(&format!(" excluding {}", self.excluded.join(", ")));
        }
        subject
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Origin {
    pub path: String,
    pub line: usize,
    pub column: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plan {
    pub pack: Option<std::sync::Arc<super::pack::PackedRule>>,
    pub origin: Origin,
    pub domain: RuleDomain,
    pub code: String,
    pub hint: String,
    pub scope: Scope,
    pub query: Query,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Query {
    InstanceName {
        constructor: String,
        name: String,
    },
    Packed(std::sync::Arc<super::pack::Selector>),
    CommentWords(Vec<String>),
    Words(Subject, Vocabulary),
    Class {
        names: Names,
        required_async_method: Option<String>,
    },
    ImportedCall(CallQuery),
    Import(ImportQuery),
    PackageFiles(Vec<String>),
}

/// An empty list forbids the call everywhere in scope.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CallQuery {
    pub target: String,
    pub allowed: Vec<ModulePattern>,
}

impl CallQuery {
    pub fn patterns(&self) -> Vec<&str> {
        self.allowed.iter().map(ModulePattern::pattern).collect()
    }
}

/// Source constraints live in Scope. All target conditions must hold.
/// A nonempty through list requires an exact entry relative to the selected package.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ImportQuery {
    pub package: Option<String>,
    pub layer: Option<String>,
    pub cross_feature: bool,
    pub through: Vec<String>,
}

impl ImportQuery {
    fn summary(&self) -> String {
        let mut subject = if self.cross_feature {
            "cross-feature imports"
        } else {
            "direct imports"
        }
        .to_owned();
        if let Some(package) = &self.package {
            subject.push_str(&format!(" of {package}"));
        }
        if let Some(layer) = &self.layer {
            subject.push_str(&format!(" targeting layer {layer}"));
        }
        if self.through.is_empty() {
            format!("Avoid {subject}")
        } else {
            format!("Route {subject} through {}", self.through.join(" or "))
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Names {
    Exact(Vec<String>),
    Suffix(Vec<String>),
}

impl Names {
    pub fn describe(&self) -> String {
        match self {
            Self::Exact(values) => format!("named {}", values.join(", ")),
            Self::Suffix(values) => format!("with a name ending in {}", values.join(", ")),
        }
    }

    pub fn matches(&self, name: &str) -> bool {
        match self {
            Self::Exact(names) => names.iter().any(|value| name == value),
            Self::Suffix(suffixes) => suffixes.iter().any(|suffix| name.ends_with(suffix)),
        }
    }
}

impl Query {
    /// The domain of a declaration that names none. Dependencies, call placement
    /// and required package files describe where code lives.
    pub fn domain(&self) -> RuleDomain {
        match self {
            Self::Import(_) | Self::ImportedCall(_) | Self::PackageFiles(_) => {
                RuleDomain::Architecture
            }
            _ => RuleDomain::Style,
        }
    }

    pub fn comment_words(words: &[&str]) -> Result<Self, String> {
        if words
            .iter()
            .any(|word| !word.chars().all(|c| c.is_alphanumeric() || c == '_'))
        {
            return Err("expected individual comment words such as 'simply'".into());
        }
        Ok(Self::CommentWords(
            words.iter().map(|word| word.to_lowercase()).collect(),
        ))
    }
}

impl Plan {
    pub fn structure_selector(&self) -> Option<&super::pack::Selector> {
        if let Query::Packed(selector) = &self.query
            && selector.structure()
        {
            Some(selector)
        } else {
            None
        }
    }

    pub fn new(
        code: &str,
        hint: String,
        scope: Scope,
        query: Query,
        origin: Origin,
    ) -> Result<Self, String> {
        if !code.strip_prefix("project/").is_some_and(|id| {
            id.starts_with(|c: char| c.is_ascii_lowercase())
                && id.split('-').all(|part| {
                    !part.is_empty()
                        && part
                            .bytes()
                            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
                })
        }) {
            return Err(format!(
                "expected a rule name like project/forbidden-name, got {code}"
            ));
        }
        Ok(Self {
            pack: None,
            origin,
            domain: query.domain(),
            code: code.to_owned(),
            hint,
            scope,
            query,
        })
    }

    pub fn summary(&self) -> String {
        if let Some(pack) = &self.pack {
            return pack.doc.summary.clone();
        }
        let subject = match &self.query {
            Query::Packed(_) => unreachable!("pack metadata"),
            Query::InstanceName { constructor, name } => {
                format!("Name the only module-level {constructor} instance {name}")
            }
            Query::Words(subject, words) => format!(
                "Avoid these words in {}s: {}",
                subject.label(),
                words.terms.join(", ")
            ),
            Query::CommentWords(words) => {
                format!("Avoid these words in comments: {}", words.join(", "))
            }
            Query::Class {
                names,
                required_async_method,
            } => {
                let pattern = names.describe();
                match required_async_method {
                    Some(method) => format!("Define async {method} on classes {pattern}"),
                    None => format!("Avoid classes {pattern}"),
                }
            }
            Query::Import(query) => query.summary(),
            Query::ImportedCall(call) if call.allowed.is_empty() => {
                format!("Avoid calls to {}", call.target)
            }
            Query::ImportedCall(call) => format!(
                "Call {} only in modules matching {}",
                call.target,
                call.patterns().join(" or ")
            ),
            Query::PackageFiles(files) => format!("Provide package files {}", files.join(", ")),
        };
        self.scope.describe(subject)
    }
}
