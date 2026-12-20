//! The contract between declaration frontends and the checker.
//! No Python syntax, file access or checker state crosses this boundary.

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plan {
    pub code: String,
    pub hint: String,
    pub layer: Option<String>,
    pub query: Query,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Query {
    CommentWords(Vec<String>),
    Class {
        names: Names,
        required_async_method: Option<String>,
    },
    ImportedCall(String),
    PackageFiles(Vec<String>),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Names {
    Exact(Vec<String>),
    Suffix(Vec<String>),
}

impl Names {
    pub fn matches(&self, name: &str) -> bool {
        match self {
            Self::Exact(names) => names.iter().any(|value| name == value),
            Self::Suffix(suffixes) => suffixes.iter().any(|suffix| name.ends_with(suffix)),
        }
    }
}

impl Query {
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
    pub fn new(
        code: &str,
        hint: String,
        layer: Option<String>,
        query: Query,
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
            code: code.to_owned(),
            hint,
            layer,
            query,
        })
    }

    pub fn summary(&self) -> String {
        let subject = match &self.query {
            Query::CommentWords(words) => {
                format!("Avoid these words in comments: {}", words.join(", "))
            }
            Query::Class {
                names,
                required_async_method,
            } => {
                let pattern = match names {
                    Names::Exact(values) => format!("named {}", values.join(", ")),
                    Names::Suffix(values) => format!("with a name ending in {}", values.join(", ")),
                };
                match required_async_method {
                    Some(method) => format!("Define async {method} on classes {pattern}"),
                    None => format!("Avoid classes {pattern}"),
                }
            }
            Query::ImportedCall(name) => format!("Avoid calls to {name}"),
            Query::PackageFiles(files) => format!("Provide package files {}", files.join(", ")),
        };
        match &self.layer {
            Some(layer) => format!("{subject} in layer {layer}"),
            None => subject,
        }
    }
}
