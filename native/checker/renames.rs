//! Retired selectors are migration advice, never aliases in the active catalog.
use super::config::errors::upgrade_guide_url;
use serde::Deserialize;
use std::collections::HashMap;
use std::sync::LazyLock;

#[derive(Deserialize)]
#[serde(untagged)]
enum Migration<'a> {
    Rename(&'a str),
    Split(Vec<&'a str>),
}

static MIGRATIONS: LazyLock<HashMap<&str, Migration<'static>>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../smelt/rules/migrations.json"))
        .expect("generated rule migration catalog")
});

static REMOVALS: LazyLock<HashMap<&str, &str>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../smelt/rules/removals.json"))
        .expect("generated rule removal catalog")
});

/// Rules renamed since v3, from the published to the current name.
static RENAMES: LazyLock<HashMap<&str, &str>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../smelt/rules/renames.json"))
        .expect("generated rule rename catalog")
});

/// The name a recorded finding has today.
pub fn current_name(name: &str) -> &str {
    RENAMES.get(name).copied().unwrap_or(name)
}

/// The first name of a rule; debt hashes it, so a rename keeps baselines valid.
pub fn published_name(name: &str) -> &str {
    RENAMES
        .iter()
        .find_map(|(old, new)| (*new == name).then_some(*old))
        .unwrap_or(name)
}

/// Why the rule a selector names was removed, if it was.
pub fn removal(key: &str) -> Option<&'static str> {
    REMOVALS
        .get(key)
        .or_else(|| REMOVALS.get(key.to_ascii_uppercase().as_str()))
        .copied()
}

fn migration(key: &str) -> Option<&'static Migration<'static>> {
    MIGRATIONS
        .get(key)
        .or_else(|| MIGRATIONS.get(key.to_ascii_uppercase().as_str()))
}

pub fn replacement(key: &str) -> Option<&'static str> {
    match migration(key)? {
        Migration::Rename(name) => Some(name),
        Migration::Split(_) => None,
    }
}

pub fn split(key: &str) -> Option<&'static [&'static str]> {
    match migration(key)? {
        Migration::Split(names) => Some(names),
        Migration::Rename(_) => None,
    }
}

/// Replacing a single source of a merged rule would broaden the exception.
pub fn safe_replacement(key: &str) -> Option<&'static str> {
    if let Some(target) = RENAMES.get(key) {
        return Some(target);
    }
    let target = replacement(key)?;
    match target {
        "visibility/prefer-private-symbol"
        | "architecture/forbidden-layer-dependency"
        | "layout/module-name-convention"
        | "typing/implicit-keyword-contract"
        | "fastapi-canon/contract-in-router" => None,
        _ => Some(target),
    }
}

pub fn retired_hint(key: &str, _names: &HashMap<&str, &str>) -> String {
    if let Some(reason) = removal(key) {
        return format!(
            "; removed because {reason}. Run `smelt config migrate --write` to delete the \
             selector, or `smelt policy sync` for a copy of Smelt Policy (see {})",
            upgrade_guide_url()
        );
    }
    if let Some(targets) = split(key) {
        return format!(
            "; split into {}. Run `smelt config migrate` (see {})",
            targets.join(", "),
            upgrade_guide_url()
        );
    }
    if let Some(target) = replacement(key) {
        return format!(
            "; renamed to \"{target}\"; run `smelt config migrate` (see {})",
            upgrade_guide_url()
        );
    }
    let family = key.trim_end_matches('/');
    if family.eq_ignore_ascii_case("frameworks") {
        return "; the frameworks family was split by library into dishka, fastapi, \
                fastapi-canon and pydantic"
            .to_owned();
    }
    let bytes = key.as_bytes();
    if family.eq_ignore_ascii_case("imports")
        || (bytes.len() >= 3
            && bytes[..3].iter().all(u8::is_ascii_uppercase)
            && bytes[3..].iter().all(u8::is_ascii_digit))
    {
        return "; code prefixes and the imports family were removed. Use full rule names"
            .to_owned();
    }
    String::new()
}
