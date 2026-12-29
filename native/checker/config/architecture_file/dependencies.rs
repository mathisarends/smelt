//! The direct grants are the product of two independent relations. Apply each
//! exact exception once, without ever creating another feature dependency.
use super::syntax::{Document, Line, ident};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

type Pair<'a> = (&'a str, &'a str);

pub(super) fn compile(doc: &Document<'_>) -> Result<Value, String> {
    let mut features = BTreeSet::new();
    for row in doc.rows("dependencies") {
        if !ident(row.key) {
            return Err(row
                .line
                .error(format!("invalid feature name '{}'", row.key)));
        }
        for &target in &row.targets {
            if !ident(target) {
                return Err(row.line.error(format!("invalid feature name '{target}'")));
            }
            if row.key == target {
                return Err(row.line.error("use 'layers' for imports inside a feature"));
            }
            features.insert((row.key, target));
        }
    }
    let mut layers = BTreeSet::new();
    for row in doc.rows("between features") {
        doc.layer(row.key, row.line)?;
        for &target in &row.targets {
            doc.layer(target, row.line)?;
            layers.insert((row.key, target));
        }
    }
    let overrides = exceptions(doc, &features, &layers)?;
    let mut allow = Vec::new();
    for (from, to) in features {
        for &(left, right) in &layers {
            if !overrides.contains_key(&((from, left), (to, right))) {
                allow
                    .push(json!({"from": format!("{from}.{left}"), "to": format!("{to}.{right}")}));
            }
        }
    }
    for (((from, left), (to, right)), granted) in overrides {
        if granted {
            allow.push(json!({"from": format!("{from}.{left}"), "to": format!("{to}.{right}")}));
        }
    }
    Ok(json!({"default": "deny", "allow": allow}))
}

type Exceptions<'a> = BTreeMap<(Pair<'a>, Pair<'a>), bool>;

fn exceptions<'a>(
    doc: &Document<'a>,
    features: &BTreeSet<Pair<'_>>,
    layers: &BTreeSet<Pair<'_>>,
) -> Result<Exceptions<'a>, String> {
    let mut overrides = BTreeMap::new();
    for row in doc.rows("exceptions") {
        let words: Vec<_> = row.key.split_whitespace().collect();
        let [action @ ("allow" | "deny"), source] = words.as_slice() else {
            return Err(row
                .line
                .error("expected 'allow' or 'deny' followed by feature.layer"));
        };
        let [target] = row.targets.as_slice() else {
            return Err(row.line.error("an exception must have exactly one target"));
        };
        let from = endpoint(doc, source, row.line)?;
        let to = endpoint(doc, target, row.line)?;
        if !features.contains(&(from.0, to.0)) {
            return Err(row.line.error(format!(
                "declare '{} -> {}' in dependencies first",
                from.0, to.0
            )));
        }
        let granted = *action == "allow";
        if overrides.insert((from, to), granted).is_some() {
            return Err(row.line.error(format!(
                "duplicate or conflicting exception for {source} -> {target}"
            )));
        }
        if layers.contains(&(from.1, to.1)) == granted {
            return Err(row
                .line
                .error(format!("redundant exception for {source} -> {target}")));
        }
    }
    Ok(overrides)
}

fn endpoint<'a>(doc: &Document<'_>, value: &'a str, line: Line<'_>) -> Result<Pair<'a>, String> {
    let Some((feature, layer)) = value.split_once('.').filter(|(feature, _)| ident(feature)) else {
        return Err(line.error(format!("expected feature.layer, got '{value}'")));
    };
    doc.layer(layer, line)?;
    Ok((feature, layer))
}
