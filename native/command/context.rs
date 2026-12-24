//! `smelt context` without its architecture briefing: the instructions for
//! writing a target. The native command writes them without starting Python,
//! which asks for the same text through `--internal-context`.
use super::args;
use super::policy::{Catalog, Policy, Resolved};
use super::{EXIT_OK, emit, load, locate, python_forced, trace};
use super::{pyjson, pytext, validate};
use crate::checker::config::errors::Issue;
use crate::checker::config::load::{LoadedConfig, load_config, rule_layers};
use crate::checker::{Entry, Guide, catalog, guides, profile, vfs};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::HashMap;
use std::env;
use std::ffi::OsString;
use std::io;
use std::path::{Path, PathBuf};

const WIDTH: usize = 88;
const FOOTER: &str = "--guide lists all instructions · --verbose shows architecture and findings";
const SECTIONS: [(&str, &str); 3] = [
    ("error", "Required"),
    ("warning", "Expected"),
    ("hint", "Review (hints; check whether they apply)"),
];

/// The text one invocation asks for.
#[derive(Debug, Default, Deserialize)]
struct Options {
    /// The features, modules and paths as typed; none names the project.
    targets: Vec<String>,
    /// List every instruction, not only those to know before an edit.
    full: bool,
    json: bool,
}

/// What the Python CLI asks for after it has read the arguments itself.
#[derive(Deserialize)]
struct Request {
    config: PathBuf,
    cwd: PathBuf,
    #[serde(flatten)]
    options: Options,
}

/// Run `smelt context` natively; `None` leaves the invocation to the Python CLI.
pub fn context(arguments: &[OsString]) -> Option<i32> {
    let (config, options) = parse(arguments)?;
    if python_forced() {
        return None;
    }
    profile::start();
    let output = profile::time("native context", || {
        let _listings = vfs::ListingCache::enable();
        let cwd = env::current_dir().map_err(|_| "no working directory")?;
        let explicit = config.as_deref().filter(|config| !config.is_empty());
        let path = locate(&cwd, explicit).ok_or("no configuration file")?;
        write(&load(&path)?, &cwd, &options)
    });
    profile::report();
    emit(&output.map_err(|reason| trace(&reason)).ok()?);
    Some(EXIT_OK)
}

/// Print the text stdin requests as `{"output": text}`, or `{"error": message}`
/// with exit code 2 for a configuration or target Python has to explain.
pub fn serve_context() -> i32 {
    let output = serde_json::from_reader(io::stdin().lock())
        .map_err(|error| error.to_string())
        .and_then(|request: Request| {
            let _listings = vfs::ListingCache::enable();
            let loaded = load_config(&request.config).map_err(|error| error.render())?;
            write(&loaded, &request.cwd, &request.options)
        });
    let (answer, code) = match output {
        Ok(output) => (json!({"output": output}), EXIT_OK),
        Err(error) => (json!({"error": error}), 2),
    };
    println!("{answer}");
    code
}

/// The configuration and the options of a `context` the core can write.
fn parse(arguments: &[OsString]) -> Option<(Option<String>, Options)> {
    let arguments = args::texts(arguments)?;
    let (mut config, mut index) = args::command(&arguments, "context")?;
    let mut options = Options::default();
    let mut verbose = false;
    let mut targets = None;
    while let Some(&argument) = arguments.get(index) {
        if !argument.starts_with('-') {
            let typed = args::positionals(&arguments[index..]);
            index += typed.len();
            if targets.replace(typed).is_some() {
                return None;
            }
            continue;
        }
        match args::split(argument) {
            ("--guide", None) => options.full = true,
            ("--verbose", None) => verbose = true,
            (name @ ("--config" | "--format"), inline) => {
                let (value, used) = args::value(&arguments, index, inline)?;
                index += used;
                match (name, value.as_str()) {
                    ("--config", _) => config = Some(value),
                    (_, "text") => options.json = false,
                    (_, "json") => options.json = true,
                    _ => return None,
                }
                continue;
            }
            _ => return None,
        }
        index += 1;
    }
    options.targets = targets.unwrap_or_default();
    // Without --guide, JSON is the architecture briefing.
    (!verbose && (options.full || !options.json)).then_some((config, options))
}

/// The text, or why Python has to explain the configuration or a target.
fn write(loaded: &LoadedConfig, cwd: &Path, options: &Options) -> Result<String, String> {
    let catalog = Catalog::new(catalog(&loaded.plans)?);
    let layers: Vec<Value> = rule_layers(&loaded.config).into_iter().cloned().collect();
    Policy::new(&catalog, &loaded.config, &layers, loaded.inherited_layers())
        .map_err(|()| "invalid rule settings")?;
    let found = guides(loaded, cwd, &options.targets)?;
    let resolved: Vec<Resolved> = found
        .contracts
        .into_iter()
        .map(|(name, package)| Resolved { name, package })
        .collect();
    validate::missing_paths(
        &loaded.config,
        loaded.path.parent().ok_or("no project root")?,
        &validate::Inventory::new(&found.modules),
        &resolved,
        &found.features,
    )
    .map_err(|()| "a configured path that matches nothing")?;
    if options.json {
        let mut documents: Vec<Value> = found.guides.iter().map(Guide::to_json).collect();
        let document = if documents.len() == 1 {
            documents.remove(0)
        } else {
            Value::Array(documents)
        };
        return Ok(pyjson::indented_ascii(&document) + "\n");
    }
    let warnings = loaded
        .warnings
        .iter()
        .map(|issue| format!("Configuration warning: {}\n", described(issue)));
    Ok(warnings.collect::<String>() + &render(&found.guides, options.full))
}

/// `str(ConfigIssue)`.
fn described(issue: &Issue) -> String {
    [
        issue.source.as_deref().unwrap_or_default(),
        &issue.path,
        &issue.message,
    ]
    .into_iter()
    .filter(|part| !part.is_empty())
    .collect::<Vec<_>>()
    .join(": ")
}

fn render(guides: &[Guide], full: bool) -> String {
    let mut lines = match guides {
        [guide] if full => full_guide(guide),
        _ => shared_guide(guides, full),
    };
    lines.push(String::new());
    lines.join("\n")
}

fn full_guide(guide: &Guide) -> Vec<String> {
    let mut lines = guide.heading();
    if guide.entries.is_empty() {
        lines.extend(["", "No rules are active for this target."].map(str::to_owned));
        return lines;
    }
    let (tests, source): (Vec<&Entry>, Vec<&Entry>) =
        guide.entries.iter().partition(|entry| entry.tests);
    lines.extend(sections(&source, true));
    if let Some(title) = guide.tests_title().filter(|_| !tests.is_empty()) {
        lines.extend([String::new(), title]);
    }
    lines.extend(sections(&tests, true));
    lines
}

/// One line per target, then each instruction once below the targets it is for.
fn shared_guide(guides: &[Guide], full: bool) -> Vec<String> {
    let mut lines = Vec::new();
    let mut entries: Vec<(&Entry, Vec<usize>)> = Vec::new();
    let mut known: HashMap<&Entry, usize> = HashMap::new();
    for (index, guide) in guides.iter().enumerate() {
        let number = index + 1;
        lines.push(if guides.len() > 1 {
            format!("[{number}] {}", guide.summary())
        } else {
            guide.summary()
        });
        for entry in guide.entries.iter().filter(|item| full || item.before_edit) {
            let position = *known.entry(entry).or_insert_with(|| {
                entries.push((entry, Vec::new()));
                entries.len() - 1
            });
            entries[position].1.push(number);
        }
    }
    let mut groups: Vec<(Vec<usize>, Vec<&Entry>)> = Vec::new();
    for (entry, targets) in entries {
        match groups.iter_mut().find(|(group, _)| *group == targets) {
            Some((_, shared)) => shared.push(entry),
            None => groups.push((targets, vec![entry])),
        }
    }
    // What most targets share comes first.
    groups.sort_by(|(left, _), (right, _)| {
        right.len().cmp(&left.len()).then_with(|| left.cmp(right))
    });
    for (targets, entries) in &groups {
        if guides.len() > 1 {
            lines.extend([String::new(), group_title(targets, guides.len())]);
        }
        let (tests, source): (Vec<&Entry>, Vec<&Entry>) =
            entries.iter().partition(|entry| entry.tests);
        lines.extend(sections(&source, full));
        if !tests.is_empty() {
            lines.extend(["", "Tests"].map(str::to_owned));
            lines.extend(sections(&tests, full));
        }
    }
    if !full {
        lines.extend(["", FOOTER].map(str::to_owned));
    }
    lines
}

fn group_title(targets: &[usize], total: usize) -> String {
    if targets.len() == total {
        return "All targets".to_owned();
    }
    let numbers: Vec<String> = targets.iter().map(usize::to_string).collect();
    let noun = if targets.len() == 1 {
        "Target"
    } else {
        "Targets"
    };
    format!("{noun} {}", numbers.join(", "))
}

/// The instructions by severity; the full guide and documents name the rule.
fn sections(entries: &[&Entry], full: bool) -> Vec<String> {
    let mut lines = Vec::new();
    for (severity, title) in SECTIONS {
        let mut matching: Vec<&&Entry> = entries
            .iter()
            .filter(|entry| entry.severity == severity)
            .collect();
        if matching.is_empty() {
            continue;
        }
        matching.sort_by(|left, right| left.code.cmp(&right.code));
        lines.extend([String::new(), format!("{title}:")]);
        for entry in matching {
            let initial = if full || entry.family == "docs" {
                format!("  {}  ", entry.code)
            } else {
                "  ".to_owned()
            };
            let subsequent = " ".repeat(if full { 10 } else { 4 });
            lines.extend(pytext::wrap(
                &entry.instruction,
                WIDTH,
                &initial,
                &subsequent,
                true,
            ));
        }
    }
    lines
}

#[cfg(test)]
mod tests {
    use super::parse;
    use std::ffi::OsString;

    fn arguments(text: &str) -> Vec<OsString> {
        text.split_whitespace().map(OsString::from).collect()
    }

    #[test]
    fn guides_parse_and_the_briefing_falls_back() {
        let (config, options) = parse(&arguments(
            "--config a.yml context app.domain src/new.py --guide --format=json",
        ))
        .expect("supported");

        assert_eq!(config.as_deref(), Some("a.yml"));
        assert_eq!(options.targets, ["app.domain", "src/new.py"]);
        assert!(options.full);
        assert!(options.json);
        let (config, options) =
            parse(&arguments("context --format text --config b.yml")).expect("supported");
        assert_eq!(config.as_deref(), Some("b.yml"));
        assert!(options.targets.is_empty());
        assert!(!options.full);
        for unsupported in [
            "context --verbose",
            "context --format json",
            "context --guide --verbose",
            "context a --guide b",
            "context --format yaml",
            "context --gui",
            "context --help",
            "context --",
            "check",
        ] {
            assert!(parse(&arguments(unsupported)).is_none(), "{unsupported}");
        }
    }
}
