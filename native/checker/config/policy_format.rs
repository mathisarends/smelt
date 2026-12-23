//! Expand v4 once, after composition and before validating the effective policy.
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

fn v4(value: &Yaml) -> bool {
    matches!(value, Yaml::Int(4) | Yaml::Float(4.0))
}

pub(super) fn expand(raw: &mut Yaml) -> Result<(), Issue> {
    let root_v4 = raw.get("version").is_some_and(v4);
    let inherited = if root_v4 {
        let default = raw
            .get("architecture")
            .and_then(|arch| arch.get("default_third_party"))
            .cloned();
        scope(raw, "")?;
        default
    } else {
        None
    };
    if let Yaml::Map(fields) = raw
        && let Some(Yaml::Map(members)) = field(fields, "members")
    {
        for (name, member) in members {
            let member_v4 = member.get("version").map_or(root_v4, v4);
            if let Some(default) = &inherited {
                inherit_third_party(member, default, member_v4);
            }
            if member_v4 {
                scope(
                    member,
                    &format!("members.{}.", name.as_str().unwrap_or_default()),
                )?;
            }
        }
    }
    Ok(())
}

fn inherit_third_party(member: &mut Yaml, default: &Yaml, member_v4: bool) {
    if let Yaml::Map(fields) = member
        && let Some(Yaml::Map(arch)) = field(fields, "architecture")
        && field(arch, "default_third_party").is_none()
    {
        if member_v4 {
            arch.push((key("default_third_party"), default.clone()));
        } else if let Some(Yaml::Map(layers)) = field(arch, "layers") {
            for (_, layer) in layers {
                if let Yaml::Map(spec) = layer {
                    apply_default(spec, default);
                }
            }
        }
    }
}

fn scope(raw: &mut Yaml, prefix: &str) -> Result<(), Issue> {
    let Yaml::Map(fields) = raw else {
        return Ok(());
    };
    if field(fields, "version").is_none() {
        fields.push((key("version"), Yaml::Int(4)));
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
    let features = !matches!(field(arch, "features"), None | Some(Yaml::Null));
    if let Some(Yaml::Map(layers)) = field(arch, "layers") {
        for (name, item) in layers {
            if let (Some(name), Yaml::Map(spec)) = (name.as_str(), item) {
                layer(
                    spec,
                    name,
                    prefix,
                    root.as_ref().and_then(Yaml::as_str),
                    &default,
                    features,
                )?;
            }
        }
    }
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
            "use optional_imports.default_entries in version 4",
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

fn layer(
    spec: &mut Fields,
    name: &str,
    prefix: &str,
    root: Option<&str>,
    default: &Yaml,
    features: bool,
) -> Result<(), Issue> {
    let path = if features {
        "feature_path"
    } else {
        "root_path"
    };
    for candidate in ["path", "feature_path", "root_path"] {
        if candidate != path && field(spec, candidate).is_some() {
            return Err(Issue::new(
                format!("{prefix}layers.{name}.{candidate}"),
                format!("use {path} in this architecture"),
            ));
        }
    }
    if let Some(relative) = take(spec, path) {
        spec.push((key("path"), relative));
    } else if let Some(root) = root
        && field(spec, "modules").is_none()
    {
        spec.push((
            key("modules"),
            Yaml::Seq(vec![key(&format!("{root}.{name}"))]),
        ));
    } else if field(spec, "modules").is_none() {
        return Err(Issue::new(
            format!("{prefix}layers.{name}"),
            format!("set {path}, modules or architecture.layer_root"),
        ));
    }
    apply_default(spec, default);
    Ok(())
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
            "expected extras and optional default_entries in version 4",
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
