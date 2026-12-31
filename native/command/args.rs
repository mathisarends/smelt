//! The `smelt check` invocations the native command runs, read as argparse
//! reads them. Anything else, including every error, is left to the Python CLI.
use crate::checker::RuleDomain;
use std::ffi::OsString;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Format {
    Text,
    Concise,
    Json,
    Sarif,
    Github,
}

#[derive(Debug, Default)]
pub struct Args {
    pub config: Option<String>,
    pub domain: Option<RuleDomain>,
    pub paths: Vec<String>,
    pub format: Option<Format>,
    /// The value of every `--select`, each a comma-separated list.
    pub select: Vec<String>,
    pub verbose: bool,
    pub strict_coverage: bool,
    pub show_coverage: bool,
    pub changed: bool,
    pub staged: bool,
    pub base: Option<String>,
}

impl Args {
    pub fn format(&self) -> Format {
        self.format.unwrap_or(Format::Text)
    }

    /// Whether one selected rule gets the rule view, which the Python CLI writes.
    pub fn rule_view(&self, selected: usize) -> bool {
        selected == 1 && self.format() == Format::Text && !self.verbose
    }

    /// Whether the check reports only the findings new since a commit.
    pub fn compares(&self) -> bool {
        self.changed || self.staged || self.base.is_some()
    }
}

/// Options that take a value, and where it goes.
fn takes_value(name: &str) -> bool {
    matches!(name, "--config" | "--format" | "--select" | "--base")
}

fn flag(args: &mut Args, name: &str) -> Option<()> {
    match name {
        "--verbose" => args.verbose = true,
        "--strict-coverage" => args.strict_coverage = true,
        "--show-coverage" => args.show_coverage = true,
        "--changed" => args.changed = true,
        "--staged" => args.staged = true,
        _ => return None,
    }
    Some(())
}

fn option(args: &mut Args, name: &str, value: String) -> Option<()> {
    match name {
        "--config" => args.config = Some(value),
        "--format" => {
            args.format = Some(match value.as_str() {
                "text" => Format::Text,
                "concise" => Format::Concise,
                "json" => Format::Json,
                "sarif" => Format::Sarif,
                "github" => Format::Github,
                _ => return None,
            });
        }
        "--select" => args.select.push(value),
        "--base" => args.base = Some(value),
        _ => return None,
    }
    Some(())
}

/// The check `arguments` ask for; `None` for any other command or option.
pub fn parse(arguments: &[OsString]) -> Option<Args> {
    let arguments = texts(arguments)?;
    let (domain, global, offset) = if let Some((config, index)) = command(&arguments, "style") {
        (Some(RuleDomain::Style), config, index)
    } else if let Some((config, index)) = command(&arguments, "architecture") {
        (Some(RuleDomain::Architecture), config, index)
    } else {
        (None, None, 0)
    };
    let (config, local) = command(&arguments[offset..], "check")?;
    let mut index = offset + local;
    let mut args = Args {
        config: config.or(global),
        domain,
        ..Args::default()
    };
    // The paths are one run of positional arguments, as argparse takes them.
    let mut paths_done = false;
    while let Some(&argument) = arguments.get(index) {
        if !argument.starts_with('-') {
            if paths_done {
                return None;
            }
            args.paths = positionals(&arguments[index..]);
            index += args.paths.len();
            paths_done = true;
            continue;
        }
        let (name, inline) = split(argument);
        if takes_value(name) {
            let (value, used) = value(&arguments, index, inline)?;
            option(&mut args, name, value)?;
            index += used;
        } else {
            if inline.is_some() {
                return None;
            }
            flag(&mut args, name)?;
            index += 1;
        }
    }
    // argparse rejects the two together.
    if (args.changed && args.staged) || (domain == Some(RuleDomain::Style) && args.strict_coverage)
    {
        return None;
    }
    Some(args)
}

/// The arguments as text; `None` when one is not valid Unicode.
pub fn texts(arguments: &[OsString]) -> Option<Vec<&str>> {
    arguments.iter().map(|argument| argument.to_str()).collect()
}

/// The `--config` before the command `name` and the index of the first argument
/// after it; `None` for any other command or global option.
pub fn command(arguments: &[&str], name: &str) -> Option<(Option<String>, usize)> {
    let mut config = None;
    let mut index = 0;
    loop {
        let argument = *arguments.get(index)?;
        if argument == name {
            return Some((config, index + 1));
        }
        let ("--config", inline) = split(argument) else {
            return None;
        };
        let (value, used) = value(arguments, index, inline)?;
        config = Some(value);
        index += used;
    }
}

/// The run of positional arguments that `arguments` start with.
pub fn positionals(arguments: &[&str]) -> Vec<String> {
    arguments
        .iter()
        .take_while(|argument| !argument.starts_with('-'))
        .map(|argument| (*argument).to_owned())
        .collect()
}

pub fn split(argument: &str) -> (&str, Option<&str>) {
    match argument.split_once('=') {
        Some((name, value)) if name.starts_with("--") => (name, Some(value)),
        _ => (argument, None),
    }
}

/// An option's value and how many arguments it used; `None` when argparse
/// would read the next argument as an option.
pub fn value(arguments: &[&str], index: usize, inline: Option<&str>) -> Option<(String, usize)> {
    if let Some(inline) = inline {
        return Some((inline.to_owned(), 1));
    }
    let value = arguments.get(index + 1)?;
    if value.starts_with('-') {
        return None;
    }
    Some(((*value).to_owned(), 2))
}

#[cfg(test)]
mod tests {
    use super::{Format, parse};
    use crate::checker::RuleDomain;
    use std::ffi::OsString;

    fn arguments(text: &str) -> Vec<OsString> {
        text.split_whitespace().map(OsString::from).collect()
    }

    #[test]
    fn domain_checks_preserve_local_config_and_coverage_scope() {
        let style = parse(&arguments("--config a.yml style --config b.yml check")).expect("style");
        assert_eq!(style.domain, Some(RuleDomain::Style));
        assert_eq!(style.config.as_deref(), Some("b.yml"));
        let architecture = parse(&arguments(
            "architecture check --config c.yml --strict-coverage",
        ))
        .expect("architecture");
        assert_eq!(architecture.domain, Some(RuleDomain::Architecture));
        assert!(architecture.strict_coverage);
        assert!(parse(&arguments("style check --strict-coverage")).is_none());
        assert!(parse(&arguments("style rules")).is_none());
    }

    #[test]
    fn supported_checks_parse_and_others_fall_back() {
        let args =
            parse(&arguments("--config a.yml check src tests --format=json")).expect("supported");

        assert_eq!(args.config.as_deref(), Some("a.yml"));
        assert_eq!(args.paths, ["src", "tests"]);
        assert_eq!(args.format(), Format::Json);
        assert!(parse(&arguments("check --fail-on warning")).is_none());
        assert!(parse(&arguments("check --show-hints")).is_none());
        assert!(!args.compares());
        let changed = parse(&arguments("check --changed --base origin/main")).expect("supported");
        assert!(changed.changed);
        assert_eq!(changed.base.as_deref(), Some("origin/main"));
        assert!(
            parse(&arguments("check --base main"))
                .expect("supported")
                .compares()
        );
        assert!(
            parse(&arguments("check --staged"))
                .expect("supported")
                .staged
        );
        let detailed = parse(&arguments(
            "check --select complexity/excess-attribute-depth --verbose",
        ))
        .expect("supported");
        assert!(!detailed.rule_view(1));
        let selected = parse(&arguments(
            "check --select complexity/excess-attribute-depth",
        ))
        .expect("supported");
        assert!(selected.rule_view(1));
        assert!(!selected.rule_view(2));
        assert!(
            !parse(&arguments(
                "check --select complexity/excess-attribute-depth --format concise"
            ))
            .expect("supported")
            .rule_view(1)
        );
        for unsupported in [
            "check --changed --staged",
            "check --base -x",
            "check --statistics",
            "check --fix",
            "check src --no-color tests",
            "check --form json",
            "check --select -X",
            "check --",
            "rules",
            "--version",
        ] {
            assert!(parse(&arguments(unsupported)).is_none(), "{unsupported}");
        }
    }

    #[test]
    fn repeated_selectors_accumulate() {
        let args =
            parse(&arguments("check --select typing,layout --select=modeling")).expect("supported");

        assert_eq!(args.select, ["typing,layout", "modeling"]);
    }
}
