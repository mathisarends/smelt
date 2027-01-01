//! Compile rule-owned options into the facts used by analysis, before layer composition.
use super::errors::{ConfigError, Issue};
use super::models::POLICY_FIELDS;
use super::policy_format::{Fields, field, key, take};
use super::yaml::{self, Yaml};
use std::sync::LazyLock;

static OPTIONS: LazyLock<Yaml> = LazyLock::new(|| {
    yaml::load(include_str!("../../../smelt/config/rule_options.json"))
        .expect("bundled rule option definitions")
});

pub(super) fn version_six(raw: &Yaml, inherited: bool) -> bool {
    match raw.get("version") {
        Some(Yaml::Int(6) | Yaml::Float(6.0)) => true,
        None => inherited,
        _ => false,
    }
}

fn parameter(key: &str) -> Option<(&'static str, &'static str)> {
    if key == "comments" {
        return Some(("layout/forbidden-comment", ""));
    }
    for (name, spec) in OPTIONS.as_map()? {
        if spec.get("group").and_then(Yaml::as_str) == Some(key) {
            return Some((name.as_str()?, ""));
        }
        if let Some(Yaml::Map(fields)) = spec.get("fields")
            && let Some((field, _)) = fields.iter().find(|(_, value)| value.as_str() == Some(key))
        {
            return Some((name.as_str()?, field.as_str()?));
        }
    }
    None
}

pub(super) fn paths(issues: &mut [Issue]) {
    for issue in issues {
        let Some((prefix, option)) = issue.path.rsplit_once("style.") else {
            continue;
        };
        let reason = option.starts_with("reasons.");
        let option = option.strip_prefix("reasons.").unwrap_or(option);
        let key = option.split(['.', '[']).next().unwrap_or_default();
        if let Some((rule, field)) = parameter(key) {
            let field = if reason { "reason" } else { field };
            let separator = if field.is_empty() { "" } else { "." };
            let tail = &option[key.len()..];
            issue.path = format!("{prefix}rules.{rule}{separator}{field}{tail}");
        }
    }
}

pub(super) fn public_error(mut error: ConfigError, version_six: bool) -> ConfigError {
    if version_six {
        paths(&mut error.issues);
    }
    error
}

/// `inherited` holds the settings of the files composed before this one. A default
/// fills only what neither they nor an enclosing scope of this file have set.
pub(super) fn compile(
    raw: &mut Yaml,
    source: &str,
    inherited: Option<&Yaml>,
) -> Result<(), ConfigError> {
    let base = inherited.and_then(|scope| scope.get("style"));
    scope(raw, source, "", &[base])?;
    let own = raw.get("style").cloned();
    let Yaml::Map(fields) = raw else {
        return Ok(());
    };
    match field(fields, "overrides") {
        Some(Yaml::Seq(rows)) => {
            for (index, row) in rows.iter_mut().enumerate() {
                let prefix = format!("overrides[{index}].");
                scope(row, source, &prefix, &[own.as_ref(), base])?;
            }
        }
        Some(Yaml::Map(rows)) => {
            let known = inherited.and_then(|scope| scope.get("overrides"));
            for (name, row) in rows {
                let name = name.as_str().unwrap_or_default();
                let earlier = known
                    .and_then(|rows| rows.get(name))
                    .and_then(|row| row.get("style"));
                let prefix = format!("overrides.{name}.");
                scope(row, source, &prefix, &[earlier, own.as_ref(), base])?;
            }
        }
        _ => {}
    }
    Ok(())
}

fn scope(
    raw: &mut Yaml,
    source: &str,
    prefix: &str,
    outer: &[Option<&Yaml>],
) -> Result<(), ConfigError> {
    let Yaml::Map(fields) = raw else {
        return Ok(());
    };
    if field(fields, "style").is_some() {
        return Err(ConfigError::one(
            &format!("{prefix}style"),
            "version 6 puts options under rules; run `smelt config migrate --write`",
            source,
        ));
    }
    let Some(Yaml::Map(rules)) = field(fields, "rules") else {
        return Ok(());
    };
    let mut style = Vec::new();
    let mut reasons = Vec::new();
    for (name, entry) in rules {
        let Some(name) = name.as_str() else { continue };
        let mut empty = Vec::new();
        let options = match entry {
            Yaml::Map(options) => options,
            Yaml::Str(value) if value == "on" => &mut empty,
            _ => continue,
        };
        let parameters = options.iter().any(|(key, _)| !control(key));
        if let Some(spec) = OPTIONS.get(name) {
            let path = format!("{prefix}rules.{name}");
            let values = extract(spec, options, &path, source, outer)?;
            for (k, v) in values {
                let name = k.as_str().expect("bundled option key");
                if let Some(previous) = field(&mut style, name) {
                    if spec.get("fields").is_some() {
                        *previous = v;
                        take(&mut reasons, name);
                    } else {
                        continue;
                    }
                } else {
                    style.push((k.clone(), v));
                }
                if let Some(reason) = field(options, "reason")
                    && POLICY_FIELDS.contains(&name)
                {
                    reasons.push((k, reason.clone()));
                }
            }
        }
        if parameters {
            if field(options, "state").is_none() {
                options.push((key("state"), key("on")));
            }
            if options.len() == 1 {
                *entry = options[0].1.clone();
            }
        }
    }
    if !reasons.is_empty() {
        style.push((key("reasons"), Yaml::Map(reasons)));
    }
    if !style.is_empty() {
        fields.push((key("style"), Yaml::Map(style)));
    }
    Ok(())
}

fn control(name: &Yaml) -> bool {
    matches!(name.as_str(), Some("state" | "reason"))
}

fn extract(
    spec: &Yaml,
    options: &mut Fields,
    path: &str,
    source: &str,
    outer: &[Option<&Yaml>],
) -> Result<Fields, ConfigError> {
    let mut values = Vec::new();
    if let Some(group) = spec.get("group") {
        let (parameters, controls): (Fields, Fields) = std::mem::take(options)
            .into_iter()
            .partition(|(k, _)| !control(k));
        *options = controls;
        if !parameters.is_empty() {
            values.push((group.clone(), Yaml::Map(parameters)));
        }
    }
    if let Some(Yaml::Map(fields)) = spec.get("fields") {
        for (name, target) in fields {
            let Some(mut value) = take(options, name.as_str().expect("bundled field name")) else {
                continue;
            };
            if target.as_str() == Some("docstrings") {
                value = match &value {
                    Yaml::Seq(items) if items.is_empty() => key("forbid"),
                    Yaml::Seq(items)
                        if items.len() == 1 && items[0].as_str() == Some("interfaces") =>
                    {
                        key("interfaces")
                    }
                    _ => {
                        return Err(ConfigError::one(
                            &format!("{path}.except"),
                            "expected [] or [interfaces]",
                            source,
                        ));
                    }
                };
            }
            values.push((target.clone(), value));
        }
    }
    if field(options, "state").is_none_or(|value| value.as_str() != Some("off"))
        && let Some(Yaml::Map(defaults)) = spec.get("defaults")
        && (values.is_empty()
            || defaults
                .iter()
                .any(|(k, _)| k.as_str() == Some("docstrings")))
    {
        for (name, value) in defaults {
            if values.iter().any(|(k, _)| k == name) || inherited(name, spec, outer) {
                continue;
            }
            values.push((name.clone(), value.clone()));
        }
    }
    Ok(values)
}

/// Whether an outer scope already decides the option or configures its rule.
fn inherited(name: &Yaml, spec: &Yaml, outer: &[Option<&Yaml>]) -> bool {
    let Some(key) = name.as_str() else {
        return false;
    };
    let related: Vec<&str> = match spec.get("fields") {
        Some(Yaml::Map(fields)) if key != "docstrings" => {
            fields.iter().filter_map(|(_, v)| v.as_str()).collect()
        }
        _ => Vec::new(),
    };
    outer.iter().flatten().any(|style| {
        style.get(key).is_some()
            || related
                .iter()
                .any(|option| style.get(option).is_some_and(is_set))
    })
}

fn is_set(value: &Yaml) -> bool {
    match value {
        Yaml::Null => false,
        Yaml::Seq(items) => !items.is_empty(),
        Yaml::Map(items) => !items.is_empty(),
        _ => true,
    }
}
