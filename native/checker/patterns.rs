//! Path and module globs with the semantics of `smelt.config.patterns`.
use regex::Regex;

pub struct PathPattern(Regex);

impl PathPattern {
    pub fn new(pattern: &str) -> Result<Self, String> {
        Self::compile(pattern, "", ")(?:/.*)?$")
    }

    /// Member names are literal paths, even when they contain glob or regex syntax.
    pub fn document<'a>(
        pattern: &str,
        members: impl Iterator<Item = &'a String>,
    ) -> Result<Self, String> {
        let Some(file) = pattern.strip_prefix("{member}/") else {
            return Self::compile(pattern, "", ")$");
        };
        let roots = members
            .filter(|path| !path.is_empty())
            .map(|path| regex::escape(path))
            .collect::<Vec<_>>()
            .join("|");
        // With no members the leading slash cannot match a project-relative path.
        Self::compile(file, &format!("(?:{roots})/"), ")$")
    }

    fn compile(pattern: &str, prefix: &str, suffix: &str) -> Result<Self, String> {
        let chars: Vec<char> = pattern.trim_matches('/').chars().collect();
        let mut expression = format!("^(?:{prefix}");
        let mut index = 0;
        while index < chars.len() {
            if chars[index..].starts_with(&['*', '*', '/']) {
                expression.push_str("(?:.*/)?");
                index += 3;
            } else if chars[index..].starts_with(&['*', '*']) {
                expression.push_str(".*");
                index += 2;
            } else {
                match chars[index] {
                    '*' => expression.push_str("[^/]*"),
                    '?' => expression.push_str("[^/]"),
                    other => expression.push_str(&regex::escape(&other.to_string())),
                }
                index += 1;
            }
        }
        expression.push_str(suffix);
        Regex::new(&expression)
            .map(Self)
            .map_err(|error| error.to_string())
    }

    /// Whether `pattern` can match a file below `directory`, judged by its segments
    /// before the first wildcard.
    pub fn reaches(pattern: &str, directory: &str) -> bool {
        pattern
            .trim_matches('/')
            .split('/')
            .take_while(|segment| !segment.contains(['*', '?']))
            .zip(directory.split('/'))
            .all(|(left, right)| left == right)
    }

    pub fn matches(&self, path: &str) -> bool {
        self.0.is_match(path)
    }
}

#[derive(Clone, Debug)]
pub struct ModulePattern {
    pattern: String,
    regex: Regex,
}

impl PartialEq for ModulePattern {
    fn eq(&self, other: &Self) -> bool {
        self.pattern == other.pattern
    }
}

impl Eq for ModulePattern {}

impl ModulePattern {
    pub fn new(pattern: &str) -> Result<Self, String> {
        let mut expression = String::from("^(?:");
        for (index, segment) in pattern.split('.').enumerate() {
            if segment == "**" {
                expression.push_str(if index == 0 {
                    r"[^.]+(?:\.[^.]+)*"
                } else {
                    r"(?:\.[^.]+)*"
                });
                continue;
            }
            if index > 0 {
                expression.push_str(r"\.");
            }
            expression.push_str(&regex::escape(segment).replace(r"\*", "[^.]*"));
        }
        expression.push_str(")$");
        Regex::new(&expression)
            .map(|regex| Self {
                pattern: pattern.to_owned(),
                regex,
            })
            .map_err(|error| error.to_string())
    }

    pub fn pattern(&self) -> &str {
        &self.pattern
    }

    /// Whether `pattern` can match a module of the top-level `package`.
    pub fn reaches(pattern: &str, package: &str) -> Result<bool, String> {
        let top = pattern.split('.').next().unwrap_or(pattern);
        Ok(Self::new(top)?.matches(package))
    }

    pub fn matches(&self, module: &str) -> bool {
        self.regex.is_match(module)
    }
}

/// A consumer names a module and everything below it; a trailing .** means the same.
pub fn selects(selector: &str, module: &str) -> bool {
    is_within(module, selector.strip_suffix(".**").unwrap_or(selector))
}

/// Whether `module` is a package that `pattern` names or lies below one.
/// A `*` stands for exactly one segment.
pub fn is_within_pattern(module: &str, pattern: &str) -> bool {
    let mut segments = module.split('.');
    pattern.split('.').all(|expected| {
        segments
            .next()
            .is_some_and(|segment| expected == "*" || expected == segment)
    })
}

/// Whether `module` is `package` or lies below it.
pub fn is_within(module: &str, package: &str) -> bool {
    module
        .strip_prefix(package)
        .is_some_and(|rest| rest.is_empty() || rest.starts_with('.'))
}
