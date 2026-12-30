//! Lists that add to an inherited one, as in `smelt.config.extended_lists`.
use super::errors::{ConfigError, Issue, Segment, format_loc};
use super::models::POLICY_FIELDS;
use super::schema::key_segment;
use super::yaml::Yaml;

type Pairs = Vec<(Yaml, Yaml)>;
/// The file that declared the nearest key of a location.
type Origin<'a> = &'a dyn Fn(&str) -> Option<String>;

/// Lists whose entries only add checks, and the pages a project keeps. Every
/// other list of exceptions is always written whole.
const EXTENDABLE_LISTS: [&str; 9] = [
    "architecture.import_graph.cycles",
    "docs.allow",
    "docs.markdown",
    "project.forbidden_directories",
    "style.dataclass_options",
    "style.forbidden_class_affixes",
    "style.forbidden_names",
    "style.third_party_reexports",
    "tests.forbidden_mock_paths",
];

/// A file's options with complete lists, and the files that declared inherited keys.
pub struct ResolvedOptions {
    pub options: Pairs,
    pub origins: Vec<(String, String)>,
}

/// Replace each `{extend: [...]}` by the inherited list and the added entries.
pub fn resolve_extensions(
    options: &[(Yaml, Yaml)],
    inherited: &[(Yaml, Yaml)],
    source: &str,
    origin: Origin<'_>,
) -> Result<ResolvedOptions, ConfigError> {
    let mut resolver = Resolver::new(Some(origin));
    let options = resolver.mapping(options, Some(inherited), &[]);
    if resolver.issues.is_empty() {
        Ok(ResolvedOptions {
            options,
            origins: resolver.origins,
        })
    } else {
        Err(ConfigError::new(resolver.issues, Some(source.to_owned())))
    }
}

/// The extensions of a workspace member's file, which has no base to extend.
pub fn misplaced_extensions(options: &Yaml) -> Vec<Issue> {
    let mut resolver = Resolver::new(None);
    if let Yaml::Map(pairs) = options {
        resolver.mapping(pairs, None, &[]);
    }
    resolver.issues
}

struct Resolver<'a> {
    origin: Option<Origin<'a>>,
    issues: Vec<Issue>,
    origins: Vec<(String, String)>,
}

impl<'a> Resolver<'a> {
    fn new(origin: Option<Origin<'a>>) -> Self {
        Self {
            origin,
            issues: Vec::new(),
            origins: Vec::new(),
        }
    }

    fn mapping(
        &mut self,
        incoming: &[(Yaml, Yaml)],
        inherited: Option<&[(Yaml, Yaml)]>,
        prefix: &[Segment],
    ) -> Pairs {
        let base = inherited.unwrap_or_default();
        let mut resolved = Vec::with_capacity(incoming.len());
        for (key, value) in incoming {
            let mut location = prefix.to_vec();
            location.push(key_segment(key));
            let previous = base
                .iter()
                .find(|(candidate, _)| candidate.same_key(key))
                .map(|(_, value)| value);
            let shown = format_loc(&location);
            let stored = match value {
                Yaml::Map(added) if value.get("extend").is_some() => {
                    if self.origin.is_some() && EXTENDABLE_LISTS.contains(&shown.as_str()) {
                        self.extended(&location, incoming, base)
                            .unwrap_or_else(|| value.clone())
                    } else if matches!(previous, Some(Yaml::Seq(_)))
                        || names_extendable_list(&location)
                    {
                        self.issues.push(Issue::new(shown, misplaced()));
                        value.clone()
                    } else {
                        Yaml::Map(self.mapping(added, previous.and_then(Yaml::as_map), &location))
                    }
                }
                Yaml::Map(nested) => {
                    Yaml::Map(self.mapping(nested, previous.and_then(Yaml::as_map), &location))
                }
                other => {
                    self.check_items(other, &location);
                    other.clone()
                }
            };
            resolved.push((key.clone(), stored));
        }
        resolved
    }

    fn check_items(&mut self, value: &Yaml, location: &[Segment]) {
        let Yaml::Seq(items) = value else { return };
        for (index, item) in items.iter().enumerate() {
            if let Yaml::Map(pairs) = item {
                let mut location = location.to_vec();
                location.push(Segment::Index(index));
                self.mapping(pairs, None, &location);
            }
        }
    }

    fn extended(
        &mut self,
        location: &[Segment],
        incoming: &[(Yaml, Yaml)],
        inherited: &[(Yaml, Yaml)],
    ) -> Option<Yaml> {
        let Some(Segment::Key(name)) = location.last() else {
            return None;
        };
        let key = format_loc(location);
        let value = lookup(incoming, name)?;
        let previous = lookup(inherited, name);
        let entries = previous.and_then(entries);
        if let Some(problem) = shape_problem(value, POLICY_FIELDS.contains(&name.as_str())) {
            self.issues.push(Issue::new(key, problem));
            return None;
        }
        let Some(entries) = entries else {
            let message = format!(
                "extend adds to the list of a base, but no base sets {key}; write a plain list, or add the base that sets it to extends"
            );
            self.issues.push(Issue::new(key, message));
            return None;
        };
        let mut combined = entries.to_vec();
        if let Some(Yaml::Seq(added)) = value.get("extend") {
            for entry in added {
                if !combined.contains(entry) {
                    combined.push(entry.clone());
                }
            }
        }
        let grown = combined.len() > entries.len();
        let count = entries.len();
        let declared = lookup(incoming, "reasons").is_some_and(|all| all.get(name).is_some());
        let own = value.get("reason");
        let reason = if own.is_some() {
            own.cloned()
        } else if declared {
            None
        } else if let Some(inline) = previous.and_then(|value| value.get("reason")) {
            let reason_key = format!("{key}.reason");
            self.inherit(reason_key.clone(), &reason_key);
            Some(inline.clone())
        } else if let Some(legacy) = lookup(inherited, "reasons").and_then(|all| all.get(name)) {
            let mut declared = location[..location.len() - 1].to_vec();
            declared.push(Segment::Key("reasons".to_owned()));
            declared.push(Segment::Key(name.clone()));
            self.inherit(format!("{key}.reason"), &format_loc(&declared));
            Some(legacy.clone())
        } else {
            None
        };
        let held = previous.map_or_else(|| key.clone(), |value| list_key(&key, value));
        let combined = Yaml::Seq(combined);
        let result = match reason {
            None => combined,
            Some(reason) => Yaml::Map(vec![
                (Yaml::Str("value".to_owned()), combined),
                (Yaml::Str("reason".to_owned()), reason),
            ]),
        };
        let stored = list_key(&key, &result);
        for index in 0..count {
            self.inherit(format!("{stored}[{index}]"), &format!("{held}[{index}]"));
        }
        if !grown && own.is_none() {
            self.inherit(key.clone(), &key);
        }
        Some(result)
    }

    fn inherit(&mut self, key: String, declared: &str) {
        if let Some(source) = self.origin.and_then(|origin| origin(declared)) {
            self.origins.push((key, source));
        }
    }
}

fn misplaced() -> String {
    format!(
        "extend works only for {} in the root configuration; write the complete list here",
        EXTENDABLE_LISTS.join(", ")
    )
}

fn shape_problem(value: &Yaml, reasoned: bool) -> Option<&'static str> {
    let named = match value.get("extend") {
        Some(Yaml::Seq(added)) => {
            !added.is_empty() && added.iter().all(|entry| entry.as_str().is_some())
        }
        _ => false,
    };
    if !named {
        return Some("extend must be a non-empty list of strings");
    }
    let known = |key: &Yaml| match key.as_str() {
        Some("extend") => true,
        Some("reason") => reasoned,
        _ => false,
    };
    if value.as_map()?.iter().all(|(key, _)| known(key)) {
        None
    } else if reasoned {
        Some("only a reason can stand beside extend; a plain list replaces the inherited one")
    } else {
        Some("extend must be the only key; a plain list replaces the inherited one")
    }
}

fn names_extendable_list(location: &[Segment]) -> bool {
    (0..location.len())
        .any(|start| EXTENDABLE_LISTS.contains(&format_loc(&location[start..]).as_str()))
}

fn entries(value: &Yaml) -> Option<&[Yaml]> {
    let list = match value {
        Yaml::Map(pairs) if pairs.len() == 2 && value.get("reason").is_some() => {
            value.get("value")?
        }
        other => other,
    };
    match list {
        Yaml::Seq(items) => Some(items),
        _ => None,
    }
}

fn list_key(key: &str, value: &Yaml) -> String {
    match value {
        Yaml::Map(_) => format!("{key}.value"),
        _ => key.to_owned(),
    }
}

fn lookup<'a>(pairs: &'a [(Yaml, Yaml)], name: &str) -> Option<&'a Yaml> {
    pairs
        .iter()
        .find(|(key, _)| key.as_str() == Some(name))
        .map(|(_, value)| value)
}
