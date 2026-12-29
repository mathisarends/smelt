//! Expand the policy once, after composition and before validating the effective policy.
//! Keep in sync with smelt/config/policy_format.py.
use super::errors::Issue;
use super::models::DOTTED_LINE;
use super::yaml::Yaml;

type Fields = Vec<(Yaml, Yaml)>;

fn key(name: &str) -> Yaml {
    Yaml::Str(name.to_owned())
}

fn field<'a>(fields: &'a mut [(Yaml, Yaml)], name: &str) -> Option<&'a mut Yaml> {
    fields
        .iter_mut()
        .find(|(k, _)| k.as_str() == Some(name))
        .map(|(_, v)| v)
}

fn take(fields: &mut Fields, name: &str) -> Option<Yaml> {
    let index = fields.iter().position(|(k, _)| k.as_str() == Some(name))?;
    Some(fields.remove(index).1)
}

pub(super) fn expand(raw: &mut Yaml) -> Result<(), Issue> {
    let inherited = raw
        .get("architecture")
        .and_then(|arch| arch.get("default_third_party"))
        .cloned();
    scope(raw, "")?;
    if let Yaml::Map(fields) = raw
        && let Some(Yaml::Map(members)) = field(fields, "members")
    {
        for (name, member) in members {
            if let Some(default) = &inherited
                && let Yaml::Map(parts) = member
                && let Some(Yaml::Map(arch)) = field(parts, "architecture")
                && field(arch, "default_third_party").is_none()
            {
                arch.push((key("default_third_party"), default.clone()));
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

fn architecture(arch: &mut Fields, prefix: &str) -> Result<(), Issue> {
    let root = take(arch, "layer_root");
    if root.as_ref().is_some_and(|r| !dotted(r)) {
        return Err(Issue::new(
            format!("{prefix}layer_root"),
            "expected a dotted package name",
        ));
    }
    let default = take(arch, "default_third_party").unwrap_or_else(|| key("allow"));
    if !matches!(default.as_str(), Some("allow" | "deny")) {
        return Err(Issue::new(
            format!("{prefix}default_third_party"),
            "expected allow or deny",
        ));
    }
    expand_layers(arch, prefix, root.as_ref().and_then(Yaml::as_str), &default)?;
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
    if field(arch, "optional_import_entries").is_some() {
        return Err(Issue::new(
            format!("{prefix}optional_import_entries"),
            "use optional_imports.default_entries in version 5",
        ));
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
            source.as_str().unwrap_or_default()
        ),
        "expected a non-empty list of feature.layer targets",
    )
}

fn dotted(value: &Yaml) -> bool {
    value.as_str().is_some_and(|s| DOTTED_LINE.is_match(s))
}

fn expand_layers(
    arch: &mut Fields,
    prefix: &str,
    root: Option<&str>,
    default: &Yaml,
) -> Result<(), Issue> {
    let features = !matches!(field(arch, "features"), None | Some(Yaml::Null));
    let by_name = match field(arch, "features") {
        Some(Yaml::Map(options)) => match take(options, "layer_paths") {
            Some(mode) if mode.as_str() == Some("by_name") => true,
            Some(_) => {
                return Err(Issue::new(
                    format!("{prefix}features.layer_paths"),
                    "expected by_name",
                ));
            }
            None => false,
        },
        _ => false,
    };
    let (paths_key, other) = if features {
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
    let declared = field(arch, "layers").is_some();
    let Yaml::Map(mut layers) = take(arch, "layers").unwrap_or_else(|| Yaml::Map(Vec::new()))
    else {
        return Err(Issue::new(
            format!("{prefix}layers"),
            "expected a mapping of layers to target lists",
        ));
    };
    let paths = settings(arch, paths_key, prefix, &layers)?;
    let modules = settings(arch, "layer_modules", prefix, &layers)?;
    let policies = settings(arch, "third_party", prefix, &layers)?;
    for (name, targets) in &mut layers {
        let Some(name) = name.as_str() else { continue };
        let location = format!("{prefix}layers.{name}");
        if !matches!(targets, Yaml::Seq(_)) {
            return Err(Issue::new(
                location,
                "expected a list of layer names. Run smelt config migrate --write to split inline settings",
            ));
        }
        let mut spec = vec![(key("may_depend_on"), std::mem::replace(targets, Yaml::Null))];
        if let Some(entries) = modules.get(name) {
            spec.push((key("modules"), entries.clone()));
        }
        if let Some(path) = paths
            .get(name)
            .cloned()
            .or_else(|| by_name.then(|| key(name)))
        {
            if !(dotted(&path) || features && path.as_str() == Some(".")) {
                let source = if paths.get(name).is_some() {
                    format!("{prefix}{paths_key}.{name}")
                } else {
                    location
                };
                return Err(Issue::new(source, "expected a dotted layer path"));
            }
            spec.push((key("path"), path));
        } else if modules.get(name).is_none() {
            let Some(root) = root else {
                return Err(Issue::new(
                    location,
                    format!("set {paths_key}, layer_modules or architecture.layer_root"),
                ));
            };
            spec.push((
                key("modules"),
                Yaml::Seq(vec![key(&format!("{root}.{name}"))]),
            ));
        }
        if let Some(policy) = policies.get(name) {
            spec.push((key("third_party"), policy.clone()));
        }
        apply_default(&mut spec, default);
        *targets = Yaml::Map(spec);
    }
    if declared {
        arch.push((key("layers"), Yaml::Map(layers)));
    }
    Ok(())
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

fn apply_default(spec: &mut Fields, default: &Yaml) {
    match field(spec, "third_party") {
        None => spec.push((
            key("third_party"),
            Yaml::Map(vec![(key("default"), default.clone())]),
        )),
        Some(Yaml::Map(policy)) => {
            if field(policy, "default").is_none() {
                policy.insert(0, (key("default"), default.clone()));
            }
        }
        _ => (),
    }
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
