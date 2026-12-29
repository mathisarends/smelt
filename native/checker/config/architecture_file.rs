//! Read an opt-in architecture document into the same inputs as inline YAML.
//! This is the only parser, also called by Python via --internal-architecture.
mod dependencies;
mod syntax;
#[cfg(test)]
mod tests;

use super::errors::ConfigError;
use super::paths;
use super::yaml::Yaml;
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use syntax::{Document, dotted, ident, pattern};

#[derive(Clone, Debug)]
pub struct Declaration {
    pub line: usize,
    pub targets: Vec<String>,
}

#[derive(Clone, Debug)]
pub struct SourceMap {
    pub path: String,
    declarations: BTreeMap<String, Declaration>,
}

impl SourceMap {
    fn new(path: String, doc: &Document<'_>) -> Self {
        let mut declarations = BTreeMap::new();
        for (name, value) in &doc.options {
            declarations.insert(
                (*name).to_owned(),
                Declaration {
                    line: value.number,
                    targets: vec![value.text.to_owned()],
                },
            );
        }
        for (name, block) in &doc.blocks {
            declarations.insert(
                (*name).to_owned(),
                Declaration {
                    line: block.header.number,
                    targets: vec![],
                },
            );
            if matches!(*name, "public" | "required") {
                continue;
            }
            for row in &block.rows {
                let key = if matches!(*name, "composition" | "shared" | "wiring") {
                    format!("{name} {}", qualify(doc.options["root"].text, row.key))
                } else if *name == "exceptions" {
                    format!(
                        "{name} {} -> {}",
                        row.key.split_whitespace().collect::<Vec<_>>().join(" "),
                        row.targets.join(", ")
                    )
                } else {
                    format!(
                        "{name} {}",
                        row.key.split_whitespace().collect::<Vec<_>>().join(" ")
                    )
                };
                declarations.insert(
                    key,
                    Declaration {
                        line: row.line.number,
                        targets: row.targets.iter().map(|name| (*name).to_owned()).collect(),
                    },
                );
            }
        }
        Self { path, declarations }
    }

    pub fn get(&self, key: &str) -> Option<&Declaration> {
        self.declarations.get(key)
    }

    /// Validate the declarations themselves, including rows that grant no
    /// layer pairs. A misspelt name should yield one error at its own row.
    pub fn dependencies(&self) -> impl Iterator<Item = (&str, &Declaration)> {
        self.declarations
            .iter()
            .filter_map(|(key, row)| key.strip_prefix("dependencies ").map(|name| (name, row)))
    }

    pub fn location(&self, key: &str) -> String {
        match self.get(key) {
            Some(row) => format!("{}:{}", self.path, row.line),
            None => self.path.clone(),
        }
    }

    pub fn row_location(&self, block: &str, name: &str) -> Option<String> {
        let key = format!("{block} {name}");
        self.get(&key).map(|_| self.location(&key))
    }
}

pub struct Reference {
    pub path: PathBuf,
    pub source: SourceMap,
    pub fields: BTreeSet<String>,
}

/// Resolve against the declaring policy, including when it is a member or base.
/// Use the same snapshot as the YAML reader, including for symlink resolution.
pub fn expand(pairs: &mut [(Yaml, Yaml)], owner: &Path) -> Result<Option<Reference>, ConfigError> {
    let Some((_, value)) = pairs
        .iter_mut()
        .find(|(k, _)| k.as_str() == Some("architecture"))
    else {
        return Ok(None);
    };
    let invalid = || {
        ConfigError::one(
            "architecture",
            "expected a mapping or a local relative .smelt path inside the policy directory",
            &paths::posix(owner),
        )
    };
    let reference = match value {
        Yaml::Str(name) => name.as_str(),
        Yaml::Map(_) => match value.get("file") {
            Some(file) => file.as_str().ok_or_else(invalid)?,
            None => return Ok(None),
        },
        _ => return Ok(None),
    };
    if !reference.ends_with(".smelt")
        || reference.starts_with('/')
        || reference.contains([':', '\\'])
        || reference.chars().any(char::is_control)
        || reference.split('/').any(|p| p == ".." || p.is_empty())
    {
        return Err(invalid());
    }
    let directory = owner.parent().unwrap_or(owner);
    let path = paths::resolve(&directory.join(reference));
    if !path.starts_with(paths::resolve(directory)) {
        return Err(invalid());
    }
    let file = paths::posix(&path);
    let text = paths::read_text(&path).map_err(|error| {
        ConfigError::one(
            "architecture",
            format!("cannot read {file}: {error}"),
            &paths::posix(owner),
        )
    })?;
    let inline = value
        .as_map()
        .into_iter()
        .flatten()
        .filter_map(|(key, _)| key.as_str())
        .filter(|key| *key != "file");
    let (arch, source) = compile(&text, &file, inline)
        .map_err(|error| ConfigError::one("", format!("{file}:{error}"), &file))?;
    let fields = arch
        .as_object()
        .into_iter()
        .flat_map(|object| object.keys().cloned())
        .collect();
    let Yaml::Map(mut expanded) = as_yaml(arch) else {
        unreachable!()
    };
    if let Yaml::Map(inline) = value {
        expanded.extend(
            inline
                .drain(..)
                .filter(|(key, _)| key.as_str() != Some("file")),
        );
    }
    *value = Yaml::Map(expanded);
    Ok(Some(Reference {
        path,
        source,
        fields,
    }))
}

fn as_yaml(value: Value) -> Yaml {
    match value {
        Value::Array(values) => Yaml::Seq(values.into_iter().map(as_yaml).collect()),
        Value::Object(object) => Yaml::Map(
            object
                .into_iter()
                .map(|(key, value)| (Yaml::Str(key), as_yaml(value)))
                .collect(),
        ),
        Value::String(value) => Yaml::Str(value),
        Value::Bool(value) => Yaml::Bool(value),
        Value::Null | Value::Number(_) => {
            unreachable!("architecture syntax only emits strings, booleans and collections")
        }
    }
}

pub fn parse_request(input: &str) -> Result<Value, String> {
    let request: Value = serde_json::from_str(input).map_err(|error| error.to_string())?;
    let text = request["text"]
        .as_str()
        .ok_or("expected an architecture document")?;
    let inline = request["inline"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str);
    let (architecture, source) = compile(text, "", inline)?;
    let dependencies: Vec<_> = source
        .dependencies()
        .map(|(name, row)| json!({"name": name, "line": row.line, "targets": row.targets}))
        .collect();
    Ok(json!({"architecture": architecture, "dependencies": dependencies}))
}

fn compile<'a>(
    text: &str,
    file: &str,
    inline: impl Iterator<Item = &'a str>,
) -> Result<(Value, SourceMap), String> {
    let doc = Document::parse(text.trim_start_matches('\u{feff}'))?;
    let root = *doc
        .options
        .get("root")
        .ok_or("1:1: missing 'root' package")?;
    if root.text != "." && !dotted(root.text) {
        return Err(root.error("expected a dotted Python package after 'root'"));
    }
    let mut arch = json!({});
    if let Some(line) = doc.options.get("transitive") {
        arch["import_graph"] = json!({"transitive": line.text.parse::<bool>()
            .map_err(|_| line.error("expected true or false after 'transitive'"))?});
    }
    let features = doc
        .options
        .get("features")
        .map(|line| {
            if line.text == "." && root.text != "." {
                Ok(root.text.to_owned())
            } else if dotted(line.text) {
                Ok(qualify(root.text, line.text))
            } else {
                Err(line.error("expected a relative feature package or '.'"))
            }
        })
        .transpose()?;
    if let Some(package) = &features {
        arch["features"] = json!({"root": package, "layer_paths": "by_name"});
        arch["cross_feature"] = dependencies::compile(&doc)?;
    } else {
        for name in ["between features", "dependencies", "exceptions"] {
            if let Some(block) = doc.blocks.get(name) {
                return Err(block
                    .header
                    .error(format!("'{name}' requires a 'features' package")));
            }
        }
        if doc.blocks.contains_key("layers") && root.text != "." {
            arch["layer_root"] = json!(root.text);
        }
    }
    layers(&doc, root.text, &mut arch)?;
    let mut source = SourceMap::new(file.to_owned(), &doc);
    packages(&doc, root.text, features.as_deref(), &mut arch, &mut source)?;
    modules(&doc, root.text, features.as_deref(), &mut arch)?;
    if arch == json!({}) {
        return Err(root.error("declare at least one architecture policy"));
    }
    for field in inline {
        if arch.get(field).is_some()
            || matches!(
                field,
                "layers"
                    | "layer_root"
                    | "feature_paths"
                    | "root_paths"
                    | "third_party"
                    | "cross_feature"
            )
            || features.is_some() && field == "layer_modules"
            || arch.get("wiring_scope").is_some() && matches!(field, "composition_root" | "wiring")
        {
            return Err(root.error(format!("architecture.{field} conflicts with the architecture file. Give this policy one owner")));
        }
    }
    Ok((arch, source))
}

fn qualify(root: &str, path: &str) -> String {
    match (root, path) {
        (".", _) => path.to_owned(),
        (_, ".") => root.to_owned(),
        _ => format!("{root}.{path}"),
    }
}

fn layers(doc: &Document<'_>, root: &str, arch: &mut Value) -> Result<(), String> {
    if let Some(block) = doc.blocks.get("layers")
        && block.rows.is_empty()
    {
        return Err(block
            .header
            .error("declare at least one layer or omit the block"));
    }
    let mut placements = BTreeMap::new();
    for row in doc.rows("layers") {
        if !ident(row.key) {
            return Err(row.line.error(format!("invalid layer name '{}'", row.key)));
        }
        for target in &row.targets {
            doc.layer(target, row.line)?;
        }
        arch["layers"][row.key] = json!(row.targets);
        if !doc.options.contains_key("features") {
            if root == "." {
                arch["layer_modules"][row.key] = json!([row.key]);
            }
            placements.insert(row.key, (row.line, vec![row.key]));
        }
    }
    for row in doc.rows("groups") {
        doc.layer(row.key, row.line)?;
        if row.targets.is_empty()
            || !row
                .targets
                .iter()
                .all(|name| dotted(name) || root != "." && *name == ".")
        {
            return Err(row
                .line
                .error("expected one or more relative module names after '='"));
        }
        let modules: Vec<_> = row.targets.iter().map(|name| qualify(root, name)).collect();
        if let Some(prefix) = arch["features"]["root"].as_str()
            && modules.iter().any(|module| {
                super::super::patterns::is_within(module, prefix)
                    || super::super::patterns::is_within(prefix, module)
            })
        {
            return Err(row.line.error("groups must be outside the feature package"));
        }
        arch["layer_modules"][row.key] = json!(modules);
        placements.insert(row.key, (row.line, row.targets.clone()));
    }
    let mut owners = BTreeMap::new();
    for (layer, (line, paths)) in placements {
        for module in paths {
            if let Some(previous) = owners.insert(module, layer) {
                return Err(line.error(format!(
                    "'{module}' belongs to both '{previous}' and '{layer}'"
                )));
            }
        }
    }
    for row in doc.rows("external") {
        doc.layer(row.key, row.line)?;
        arch["third_party"][row.key] = match row.targets.as_slice() {
            [] => json!("deny"),
            ["*"] => json!("allow"),
            targets if targets.iter().all(|name| dotted(name)) => {
                json!({"default": "deny", "allow": targets})
            }
            _ => {
                return Err(row
                    .line
                    .error("expected dotted import names, [] or * on its own"));
            }
        };
    }
    Ok(())
}

fn packages(
    doc: &Document<'_>,
    root: &str,
    features: Option<&str>,
    arch: &mut Value,
    source: &mut SourceMap,
) -> Result<(), String> {
    let mut policies = Map::new();
    for section in ["public", "required"] {
        for row in doc.rows(section) {
            let words: Vec<_> = row.key.split_whitespace().collect();
            let package = match words.as_slice() {
                ["feature", name] if pattern(name) => {
                    let prefix = features.ok_or_else(|| {
                        row.line
                            .error("feature selector requires a 'features' package")
                    })?;
                    format!("{prefix}.{name}")
                }
                ["package", "."] if root != "." => root.to_owned(),
                ["package", name] if pattern(name) => qualify(root, name),
                _ => {
                    return Err(row
                        .line
                        .error("expected 'feature <pattern>' or 'package <pattern>'"));
                }
            };
            let policy = policies
                .entry(package.clone())
                .or_insert_with(|| json!({"match": package}));
            if policy.get(section).is_some() {
                return Err(row
                    .line
                    .error(format!("duplicate {section} policy for '{package}'")));
            }
            if section == "required" {
                if row.targets.is_empty() || !row.targets.iter().all(|name| dotted(name)) {
                    return Err(row.line.error("expected one or more required module names"));
                }
            } else {
                for &entry in &row.targets {
                    if entry != "."
                        && !entry
                            .split('.')
                            .all(|part| ident(part) || matches!(part, "*" | "**"))
                    {
                        return Err(row.line.error(format!("invalid public entry '{entry}'")));
                    }
                }
                policy["require_public"] = json!(false);
            }
            policy[section] = json!(row.targets);
            source.declarations.insert(
                format!("{section} {package}"),
                Declaration {
                    line: row.line.number,
                    targets: row.targets.iter().map(|name| (*name).to_owned()).collect(),
                },
            );
        }
    }
    if !policies.is_empty() {
        arch["packages"] = Value::Object(policies);
    }
    Ok(())
}

fn modules(
    doc: &Document<'_>,
    root: &str,
    features: Option<&str>,
    arch: &mut Value,
) -> Result<(), String> {
    for (block, field) in [
        ("composition", "composition_root"),
        ("wiring", "wiring"),
        ("shared", "shared"),
    ] {
        if !doc.blocks.contains_key(block) {
            continue;
        }
        let mut modules = vec![];
        for row in doc.rows(block) {
            if !(dotted(row.key) || block == "wiring" && pattern(row.key)) {
                return Err(row
                    .line
                    .error(format!("invalid {block} module '{}'", row.key)));
            }
            let module = qualify(root, row.key);
            if block == "composition"
                && let Some(prefix) = features
                && super::super::patterns::is_within(&module, prefix)
                && module
                    .rsplit_once('.')
                    .is_none_or(|(parent, _)| parent != prefix)
            {
                return Err(row
                    .line
                    .error("composition must be outside features, use wiring inside a feature"));
            }
            modules.push(module);
        }
        arch[field] = json!(modules);
        if block != "shared" {
            arch["wiring_scope"] = json!("feature");
        }
    }
    Ok(())
}
