//! Retired selectors are migration advice, never aliases in the active catalog.
use super::config::errors::upgrade_guide_url;
use std::collections::HashMap;
use std::sync::LazyLock;

static MIGRATIONS: LazyLock<HashMap<&str, &str>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../smelt/rules/migrations.json"))
        .expect("generated rule migration catalog")
});

static REMOVALS: LazyLock<HashMap<&str, &str>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../smelt/rules/removals.json"))
        .expect("generated rule removal catalog")
});

/// Why the rule a selector names was removed, if it was.
pub fn removal(key: &str) -> Option<&'static str> {
    REMOVALS
        .get(key)
        .or_else(|| REMOVALS.get(key.to_ascii_uppercase().as_str()))
        .copied()
}

/// The v3 rule that covers a retired selector.
pub fn replacement(key: &str) -> Option<&'static str> {
    MIGRATIONS
        .get(key)
        .or_else(|| MIGRATIONS.get(key.to_ascii_uppercase().as_str()))
        .copied()
}

/// Replacing a single source of a merged rule would broaden the exception.
pub fn safe_replacement(key: &str) -> Option<&'static str> {
    let target = replacement(key)?;
    match target {
        "visibility/prefer-private-symbol"
        | "architecture/forbidden-layer-dependency"
        | "layout/module-name-convention"
        | "typing/implicit-keyword-contract"
        | "frameworks/fastapi-canon-contract-in-router" => None,
        _ => Some(target),
    }
}

pub fn retired_hint(key: &str, _names: &HashMap<&str, &str>) -> String {
    if let Some(reason) = removal(key) {
        return format!(
            "; removed because {reason}. Delete the selector, or run `smelt config migrate` (see {})",
            upgrade_guide_url()
        );
    }
    if let Some(target) = replacement(key) {
        return format!(
            "; renamed to \"{target}\"; run `smelt config migrate` (see {})",
            upgrade_guide_url()
        );
    }
    let bytes = key.as_bytes();
    if key.trim_end_matches('/').eq_ignore_ascii_case("imports")
        || (bytes.len() >= 3
            && bytes[..3].iter().all(u8::is_ascii_uppercase)
            && bytes[3..].iter().all(u8::is_ascii_digit))
    {
        return "; code prefixes and the imports family were removed. Use full rule names"
            .to_owned();
    }
    String::new()
}
