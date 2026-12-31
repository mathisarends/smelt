//! Expand the policy once, after composition and before validating the effective policy.
//! Keep in sync with smelt/config/policy_format.py and smelt/config/layer_placement.py.
use super::architecture::EVERYWHERE;
use super::errors::Issue;
use super::models::{DOTTED_LINE, is_module_pattern};
use super::yaml::Yaml;

pub(super) type Fields = Vec<(Yaml, Yaml)>;

const MIGRATE: &str = "Run smelt config migrate --write";

pub(super) fn key(name: &str) -> Yaml {
    Yaml::Str(name.to_owned())
}

pub(super) fn field<'a>(fields: &'a mut [(Yaml, Yaml)], name: &str) -> Option<&'a mut Yaml> {
    fields
        .iter_mut()
        .find(|(k, _)| k.as_str() == Some(name))
        .map(|(_, v)| v)
}

pub(super) fn take(fields: &mut Fields, name: &str) -> Option<Yaml> {
    let index = fields.iter().position(|(k, _)| k.as_str() == Some(name))?;
    Some(fields.remove(index).1)
}

pub(super) fn expand(raw: &mut Yaml) -> Result<(), Issue> {
    let closed = raw
        .get("architecture")
        .and_then(|arch| arch.get("third_party"))
        .is_some_and(|policy| !matches!(policy, Yaml::Null));
    scope(raw, "")?;
    if let Yaml::Map(fields) = raw
        && let Some(Yaml::Map(members)) = field(fields, "members")
    {
        for (name, member) in members {
            if closed
                && let Yaml::Map(parts) = member
                && let Some(Yaml::Map(arch)) = field(parts, "architecture")
                && field(arch, "third_party").is_none()
            {
                arch.push((key("third_party"), Yaml::Map(Vec::new())));
            }
            scope(
                member,
                &format!("members.{}.", name.as_str().unwrap_or_default()),
            )?;
        }
    }
    Ok(())
}

fn scope(raw: &mut Yaml, prefix: &str) -> Result<(), Issue> {
    let Yaml::Map(fields) = raw else {
        return Ok(());
    };
    if field(fields, "version").is_none() {
        fields.push((key("version"), Yaml::Int(5)));
    }
    if let Some(Yaml::Map(project)) = field(fields, "project")
        && let Some(value @ Yaml::Map(_)) = field(project, "exclude")
        && let Yaml::Map(entries) = std::mem::replace(value, Yaml::Null)
    {
        *value = Yaml::Seq(
            entries
                .into_iter()
                .map(|(path, reason)| Yaml::Map(vec![(key("path"), path), (key("reason"), reason)]))
                .collect(),
        );
    }
    if let Some(Yaml::Map(arch)) = field(fields, "architecture") {
        architecture(arch, &format!("{prefix}architecture."))?;
    }
    if let Some(rows) = field(fields, "overrides") {
        targets(rows, &format!("{prefix}overrides"))?;
    }
    Ok(())
}

/// Settings that version 5 no longer reads and what replaces them.
fn removed_setting(name: &str) -> Option<String> {
    match name {
        "default_third_party" => Some(format!(
            "use third_party, which allows only what it lists. {MIGRATE}"
        )),
        "importers" => Some(format!(
            "list the libraries under the importing modules in third_party. {MIGRATE}"
        )),
        "optional_import_entries" => {
            Some("use optional_imports.default_entries in version 5".to_owned())
        }
        _ => None,
    }
}

fn architecture(arch: &mut Fields, prefix: &str) -> Result<(), Issue> {
    for name in [
        "default_third_party",
        "importers",
        "optional_import_entries",
    ] {
        if field(arch, name).is_some()
            && let Some(message) = removed_setting(name)
        {
            return Err(Issue::new(format!("{prefix}{name}"), message));
        }
    }
    if let Some(features) = field(arch, "features")
        && features.as_str().is_some()
    {
        *features = Yaml::Map(vec![(key("root"), features.clone())]);
    }
    expand_layers(arch, prefix)?;
    check_third_party(arch, prefix)?;
    if let Some(rows) = field(arch, "packages") {
        targets(rows, &format!("{prefix}packages"))?;
    }
    if let Some(Yaml::Map(cross)) = field(arch, "cross_feature")
        && let Some(value @ Yaml::Map(_)) = field(cross, "allow")
        && let Yaml::Map(allow) = std::mem::replace(value, Yaml::Null)
    {
        let mut edges = Vec::new();
        for (source, targets) in allow {
            let Yaml::Seq(items) = targets else {
                return Err(edge_issue(prefix, &source));
            };
            if items.is_empty() {
                return Err(edge_issue(prefix, &source));
            }
            edges.extend(
                items.into_iter().map(|target| {
                    Yaml::Map(vec![(key("from"), source.clone()), (key("to"), target)])
                }),
            );
        }
        *value = Yaml::Seq(edges);
    }
    if let Some(Yaml::Map(optional)) = field(arch, "optional_imports") {
        extras(optional, &format!("{prefix}optional_imports"))?;
    }
    Ok(())
}

fn edge_issue(prefix: &str, source: &Yaml) -> Issue {
    Issue::new(
        format!(
            "{prefix}cross_feature.allow.{}",
            source.as_str().map_or_else(|| source.repr(), str::to_owned)
        ),
        "expected a non-empty list of feature.layer targets",
    )
}

fn dotted(value: &Yaml) -> bool {
    value.as_str().is_some_and(|s| DOTTED_LINE.is_match(s))
}

fn expand_layers(arch: &mut Fields, prefix: &str) -> Result<(), Issue> {
    let rooted = match field(arch, "layer_root") {
        None | Some(Yaml::Null) => false,
        Some(root) if !dotted(root) => {
            return Err(Issue::new(
                format!("{prefix}layer_root"),
                "expected a dotted package name",
            ));
        }
        Some(_) => true,
    };
    let paths_key = placement(arch, prefix)?;
    let by_name = paths_key == "feature_paths";
    let neighbors = named_neighbors(arch);
    let declared = field(arch, "layers").is_some();
    let Yaml::Map(mut layers) = take(arch, "layers").unwrap_or_else(|| Yaml::Map(Vec::new()))
    else {
        return Err(Issue::new(
            format!("{prefix}layers"),
            "expected a mapping of layers to target lists",
        ));
    };
    if field(&mut layers, EVERYWHERE).is_some() {
        return Err(Issue::new(
            format!("{prefix}layers.{EVERYWHERE}"),
            format!("rename this layer; third_party.{EVERYWHERE} means all layers"),
        ));
    }
    let paths = settings(arch, paths_key, prefix, &layers)?;
    let modules = settings(arch, "layer_modules", prefix, &layers)?;
    for (name, targets) in &mut layers {
        let named = dotted(name);
        let Some(name) = name.as_str() else { continue };
        let location = format!("{prefix}layers.{name}");
        if !matches!(targets, Yaml::Seq(_)) {
            return Err(Issue::new(
                location,
                format!("expected a list of layer names. {MIGRATE} to split inline settings"),
            ));
        }
        let mut spec = vec![(key("may_depend_on"), std::mem::replace(targets, Yaml::Null))];
        if let Some(entries) = modules.get(name) {
            spec.push((key("modules"), entries.clone()));
        }
        let bound = modules.get(name).is_some();
        match paths.get(name) {
            Some(Yaml::Null) if by_name => {
                if !bound && !(named && neighbors.as_ref().is_some_and(|place| place.holds(name))) {
                    return Err(Issue::new(
                        format!("{prefix}{paths_key}.{name}"),
                        format!("null leaves this layer without modules; set layer_modules.{name}"),
                    ));
                }
            }
            Some(path) => {
                if !(dotted(path) || by_name && path.as_str() == Some(".")) {
                    return Err(Issue::new(
                        format!("{prefix}{paths_key}.{name}"),
                        "expected a dotted layer path",
                    ));
                }
                spec.push((key("path"), path.clone()));
            }
            None if by_name && named => spec.push((key("path"), key(name))),
            None if !bound && !(rooted && named) => {
                let options = if by_name {
                    "set feature_paths or layer_modules"
                } else {
                    "set root_paths, layer_modules or architecture.layer_root"
                };
                return Err(Issue::new(location, options));
            }
            None => {}
        }
        *targets = Yaml::Map(spec);
    }
    if declared {
        arch.push((key("layers"), Yaml::Map(layers)));
    }
    Ok(())
}

/// Where the lookup by name places a layer outside the features.
struct NamedNeighbors {
    package: String,
    features: Option<String>,
}

impl NamedNeighbors {
    fn holds(&self, layer: &str) -> bool {
        self.features.as_deref() != Some(format!("{}.{layer}", self.package).as_str())
    }
}

fn named_neighbors(arch: &mut Fields) -> Option<NamedNeighbors> {
    let features = field(arch, "features")
        .and_then(|features| features.get("root"))
        .and_then(Yaml::as_str)
        .map(str::to_owned);
    let package = match field(arch, "layer_root").and_then(|root| root.as_str()) {
        Some(root) => root.to_owned(),
        None => features.as_deref()?.rsplit_once('.')?.0.to_owned(),
    };
    Some(NamedNeighbors { package, features })
}

/// The setting that places layers: inside each feature, or inside every root package.
fn placement(arch: &mut Fields, prefix: &str) -> Result<&'static str, Issue> {
    let features = field(arch, "features").filter(|value| !matches!(value, Yaml::Null));
    if let Some(Yaml::Map(options)) = &features
        && options
            .iter()
            .any(|(name, _)| name.as_str() == Some("layer_paths"))
    {
        return Err(Issue::new(
            format!("{prefix}features.layer_paths"),
            format!(
                "remove it; features place layers by name unless feature_paths differs. {MIGRATE}"
            ),
        ));
    }
    let (paths_key, other) = if features.is_some() {
        ("feature_paths", "root_paths")
    } else {
        ("root_paths", "feature_paths")
    };
    if field(arch, other).is_some() {
        return Err(Issue::new(
            format!("{prefix}{other}"),
            format!("use {paths_key} in this architecture"),
        ));
    }
    Ok(paths_key)
}

fn check_third_party(arch: &mut Fields, prefix: &str) -> Result<(), Issue> {
    let layers: Vec<String> = match field(arch, "layers") {
        Some(Yaml::Map(layers)) => layers
            .iter()
            .filter_map(|(name, _)| name.as_str().map(str::to_owned))
            .collect(),
        _ => Vec::new(),
    };
    let path = format!("{prefix}third_party");
    let policy = match field(arch, "third_party") {
        None | Some(Yaml::Null) => return Ok(()),
        Some(Yaml::Map(policy)) => policy,
        Some(_) => {
            return Err(Issue::new(
                path,
                "expected a mapping of layers or modules to library lists",
            ));
        }
    };
    let everywhere = field(policy, EVERYWHERE).cloned();
    for (name, libraries) in policy.iter() {
        let name = name.as_str().map_or_else(|| name.repr(), str::to_owned);
        let location = format!("{path}.{name}");
        let layer = layers.contains(&name);
        check_libraries(libraries, &location, layer)?;
        if layer || name == EVERYWHERE {
            continue;
        }
        check_module_key(&name, &location, &layers)?;
        if let (Yaml::Seq(items), Some(Yaml::Seq(shared))) = (libraries, &everywhere)
            && let Some(library) = items
                .iter()
                .find(|item| shared.contains(item))
                .and_then(Yaml::as_str)
        {
            return Err(Issue::new(
                location,
                format!("{library} is already allowed {EVERYWHERE}; keep one entry"),
            ));
        }
    }
    Ok(())
}

fn check_libraries(value: &Yaml, path: &str, layer: bool) -> Result<(), Issue> {
    if layer && value.as_str() == Some("any") {
        return Ok(());
    }
    if matches!(value, Yaml::Map(_)) || matches!(value.as_str(), Some("allow" | "deny")) {
        return Err(Issue::new(
            path,
            format!("expected a list of libraries. {MIGRATE}"),
        ));
    }
    if matches!(value, Yaml::Seq(items) if items.iter().all(dotted)) {
        return Ok(());
    }
    let expected = "expected a list of dotted library names";
    Err(Issue::new(
        path,
        if layer {
            format!("{expected} or any")
        } else {
            expected.to_owned()
        },
    ))
}

fn check_module_key(name: &str, path: &str, layers: &[String]) -> Result<(), Issue> {
    if name.ends_with(".**") {
        return Err(Issue::new(
            path,
            "drop .**; a module entry also covers the modules below it",
        ));
    }
    if is_module_pattern(name) {
        return Ok(());
    }
    let known: Vec<&str> = std::iter::once(EVERYWHERE)
        .chain(layers.iter().map(String::as_str))
        .collect();
    Err(Issue::new(
        path,
        format!("expected {} or a dotted module", known.join(", ")),
    ))
}

fn settings(arch: &mut Fields, name: &str, prefix: &str, layers: &Fields) -> Result<Yaml, Issue> {
    let entries = take(arch, name).unwrap_or_else(|| Yaml::Map(Vec::new()));
    let Some(values) = entries.as_map() else {
        return Err(Issue::new(
            format!("{prefix}{name}"),
            "expected a mapping keyed by layer",
        ));
    };
    for (layer, _) in values {
        if !layers.iter().any(|(key, _)| key == layer) {
            let layer = layer.as_str().map_or_else(|| layer.repr(), str::to_owned);
            return Err(Issue::new(
                format!("{prefix}{name}.{layer}"),
                format!("unknown layer \"{layer}\""),
            ));
        }
    }
    Ok(entries)
}

fn extras(raw: &mut Fields, path: &str) -> Result<(), Issue> {
    let defaults = take(raw, "default_entries").unwrap_or_else(|| Yaml::Seq(Vec::new()));
    let Some(Yaml::Map(mut entries)) = take(raw, "extras").filter(|_| raw.is_empty()) else {
        return Err(Issue::new(
            path,
            "expected extras and optional default_entries in version 5",
        ));
    };
    let defaults = match defaults {
        Yaml::Seq(items) if items.iter().all(dotted) => items,
        _ => {
            return Err(Issue::new(
                format!("{path}.default_entries"),
                "expected a list of dotted module names",
            ));
        }
    };
    for (name, spec) in &mut entries {
        let location = format!("{path}.extras.{}", name.as_str().unwrap_or_default());
        let Yaml::Map(policy) = spec else {
            return Err(Issue::new(location, "expected an extra mapping"));
        };
        let additions = take(policy, "add_entries");
        if field(policy, "entries").is_some() {
            if additions.is_some() {
                return Err(Issue::new(
                    location,
                    "choose entries or add_entries, not both",
                ));
            }
        } else {
            let mut modules = defaults.clone();
            if let Some(additions) = additions {
                let Yaml::Seq(items) = additions else {
                    return Err(Issue::new(
                        format!("{location}.add_entries"),
                        "expected a list of module names",
                    ));
                };
                modules.extend(items);
            }
            policy.push((key("entries"), Yaml::Seq(modules)));
        }
        if matches!(field(policy, "entries"), Some(Yaml::Seq(items)) if items.is_empty()) {
            return Err(Issue::new(
                location,
                "at least one entry is required after applying default_entries",
            ));
        }
    }
    *raw = entries;
    Ok(())
}

fn targets(value: &mut Yaml, path: &str) -> Result<(), Issue> {
    let Yaml::Seq(rows) = value else {
        return Ok(());
    };
    let mut result = Vec::new();
    for (index, row) in rows.iter_mut().enumerate() {
        let location = format!("{path}[{index}]");
        let Yaml::Map(fields) = row else {
            return Err(Issue::new(location, "expected a policy mapping"));
        };
        let patterns = match take(fields, "match") {
            Some(Yaml::Str(s)) if !s.is_empty() => vec![Yaml::Str(s)],
            Some(Yaml::Seq(seq))
                if !seq.is_empty()
                    && seq
                        .iter()
                        .all(|v| v.as_str().is_some_and(|s| !s.is_empty())) =>
            {
                seq
            }
            _ => {
                return Err(Issue::new(
                    format!("{location}.match"),
                    "expected a package pattern or a non-empty list of patterns",
                ));
            }
        };
        for pattern in patterns {
            let target = pattern.as_str().unwrap_or_default();
            let mut item = fields.clone();
            item.push((key("match"), pattern.clone()));
            let label = if field(&mut result, target).is_some() {
                key(&format!("{target}#{index}"))
            } else {
                pattern
            };
            result.push((label, Yaml::Map(item)));
        }
    }
    *value = Yaml::Map(result);
    Ok(())
}
