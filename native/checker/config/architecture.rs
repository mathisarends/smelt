//! The `architecture` section the dependency rules read.
use super::schema::string_list;
use crate::checker::patterns::{ModulePattern, is_within};
use serde_json::Value;

const DEFAULT_CYCLE_SCOPES: [&str; 3] = ["features", "layers", "siblings"];

pub struct ImporterPolicy {
    /// The key: the dependency itself, or the name of a group of dependencies.
    pub name: String,
    pub dependencies: Vec<String>,
    only: Vec<ModulePattern>,
    pub reason: Option<String>,
    /// `indirect: allow`: reaching a dependency through an allowed importer needs no
    /// third-party grant.
    pub indirect_allowed: bool,
}

impl ImporterPolicy {
    fn from_config(name: &str, policy: &Value) -> Result<Self, String> {
        Ok(Self {
            name: name.to_owned(),
            dependencies: if policy["dependencies"].is_array() {
                string_list(policy.get("dependencies"))
            } else {
                vec![name.to_owned()]
            },
            only: string_list(policy.get("only"))
                .iter()
                .map(|pattern| ModulePattern::new(pattern))
                .collect::<Result<_, _>>()?,
            reason: policy["reason"].as_str().map(str::to_owned),
            indirect_allowed: policy["indirect"] == "allow",
        })
    }

    /// The dependency of this policy that `name` lies within.
    pub fn governs(&self, name: &str) -> Option<&str> {
        self.dependencies
            .iter()
            .find(|dependency| is_within(name, dependency))
            .map(String::as_str)
    }

    /// Whether `module` is one of the allowed direct importers.
    pub fn allows(&self, module: &str) -> bool {
        self.only.iter().any(|pattern| pattern.matches(module))
    }

    pub fn patterns(&self) -> Vec<String> {
        self.only
            .iter()
            .map(|pattern| pattern.pattern().to_owned())
            .collect()
    }
}

pub struct OptionalImports {
    pub extra: String,
    pub entries: Vec<String>,
    pub imports: Vec<String>,
}

pub struct Architecture {
    pub source: Option<super::architecture_file::SourceMap>,
    pub feature_wiring: bool,
    pub optional_imports: Vec<OptionalImports>,
    pub importers: Vec<ImporterPolicy>,
    pub features: Option<Features>,
    pub shared: Vec<String>,
    pub composition_root: Vec<String>,
    pub wiring: Vec<ModulePattern>,
    pub layers: Vec<Layer>,
    pub cross_feature: CrossFeature,
    pub import_graph: ImportGraphPolicy,
    /// `architecture.members`: a member path glob and the member globs it may import.
    pub members: Vec<(String, Vec<String>)>,
}

impl Architecture {
    pub fn assembly_location(&self, module: &str) -> Option<String> {
        let source = self.source.as_ref()?;
        if let Some(location) = source.row_location("composition", module) {
            return Some(location);
        }
        if let Some(pattern) = self.wiring.iter().find(|pattern| pattern.matches(module)) {
            return source.row_location("wiring", pattern.pattern());
        }
        let prefix = self
            .shared
            .iter()
            .find(|prefix| is_within(module, prefix))?;
        source.row_location("shared", prefix)
    }

    pub fn from_config(section: &Value) -> Result<Self, String> {
        let wiring = string_list(section.get("wiring"))
            .iter()
            .map(|pattern| ModulePattern::new(pattern))
            .collect::<Result<_, _>>()?;
        let layers = section["layers"]
            .as_object()
            .into_iter()
            .flatten()
            .map(|(name, layer)| Layer::from_config(name, layer))
            .collect();
        let shared = string_list(section.get("optional_import_entries"));
        Ok(Self {
            source: None,
            feature_wiring: section["wiring_scope"] == "feature",
            optional_imports: section["optional_imports"]
                .as_object()
                .into_iter()
                .flatten()
                .map(|(extra, policy)| {
                    // The shared entries come first, then the extra's own.
                    let mut entries = shared.clone();
                    for entry in string_list(policy.get("entries")) {
                        if !entries.contains(&entry) {
                            entries.push(entry);
                        }
                    }
                    OptionalImports {
                        extra: extra.clone(),
                        entries,
                        imports: string_list(policy.get("imports")),
                    }
                })
                .collect(),
            importers: section["importers"]
                .as_object()
                .into_iter()
                .flatten()
                .map(|(name, policy)| ImporterPolicy::from_config(name, policy))
                .collect::<Result<_, _>>()?,
            features: Features::from_config(&section["features"]),
            shared: string_list(section.get("shared")),
            composition_root: string_list(section.get("composition_root")),
            wiring,
            layers,
            cross_feature: CrossFeature::from_config(&section["cross_feature"]),
            import_graph: ImportGraphPolicy::from_config(&section["import_graph"]),
            members: section["members"]
                .as_object()
                .into_iter()
                .flatten()
                .map(|(pattern, member)| {
                    (pattern.clone(), string_list(member.get("may_depend_on")))
                })
                .collect(),
        })
    }

    pub fn layer(&self, name: &str) -> Option<&Layer> {
        self.layers.iter().find(|layer| layer.name == name)
    }

    /// The explicit module prefixes of each layer, in declaration order.
    pub fn module_bindings(&self) -> impl Iterator<Item = (&str, &str)> {
        self.layers.iter().flat_map(|layer| {
            layer
                .modules
                .iter()
                .map(|prefix| (prefix.as_str(), layer.name.as_str()))
        })
    }
}

pub struct Features {
    pub root: Option<String>,
    pub pattern: Option<String>,
    /// Direct child modules of the features package are features too.
    pub include_modules: bool,
}

impl Features {
    fn from_config(section: &Value) -> Option<Self> {
        section.is_object().then(|| Self {
            root: section["root"].as_str().map(str::to_owned),
            pattern: section["pattern"].as_str().map(str::to_owned),
            include_modules: section["include_modules"] == true,
        })
    }
}

pub struct Layer {
    pub name: String,
    pub path: Option<String>,
    pub modules: Vec<String>,
    pub may_depend_on: Vec<String>,
    pub third_party: ThirdParty,
}

impl Layer {
    fn from_config(name: &str, section: &Value) -> Self {
        Self {
            name: name.to_owned(),
            path: section["path"].as_str().map(str::to_owned),
            modules: string_list(section.get("modules")),
            may_depend_on: string_list(section.get("may_depend_on")),
            third_party: ThirdParty::from_config(&section["third_party"]),
        }
    }
}

pub struct ThirdParty {
    pub deny_by_default: bool,
    pub default_source: Option<String>,
    pub allow: Vec<String>,
    pub deny: Vec<String>,
}

impl ThirdParty {
    fn from_config(section: &Value) -> Self {
        let default = section.as_str().or_else(|| section["default"].as_str());
        Self {
            deny_by_default: default == Some("deny"),
            default_source: None,
            allow: string_list(section.get("allow")),
            deny: string_list(section.get("deny")),
        }
    }

    /// Whether this policy rejects any of the imported `names`.
    pub fn denies(&self, names: &[&str]) -> bool {
        let listed =
            |name: &str, entries: &[String]| entries.iter().any(|entry| is_within(name, entry));
        if self.deny_by_default {
            !names.iter().all(|name| listed(name, &self.allow))
        } else {
            names.iter().any(|name| listed(name, &self.deny))
        }
    }
}

pub enum Allowance {
    /// `layer -> layer` for every pair of features.
    Layers {
        label: String,
        source: String,
        target: String,
    },
    /// `{from: feature.layer, to: feature.layer}`.
    Edge { source: String, target: String },
}

pub struct CrossFeature {
    pub deny_by_default: bool,
    pub allow: Vec<Allowance>,
}

impl CrossFeature {
    fn from_config(section: &Value) -> Self {
        let allow = section["allow"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Allowance::from_config)
            .collect();
        Self {
            deny_by_default: section["default"].as_str() != Some("allow"),
            allow,
        }
    }

    pub fn allows(
        &self,
        (source_feature, source_layer): (&str, &str),
        (target_feature, target_layer): (&str, &str),
    ) -> bool {
        self.allow.iter().any(|allowance| {
            allowance.matches(
                (source_feature, source_layer),
                (target_feature, target_layer),
            )
        })
    }

    /// The allowances that can apply to an import from this feature.
    pub fn labels_from(&self, feature: &str) -> Vec<String> {
        self.allow
            .iter()
            .filter(|allowance| match allowance {
                Allowance::Layers { .. } => true,
                Allowance::Edge { source, .. } => source
                    .strip_prefix(feature)
                    .is_some_and(|layer| layer.starts_with('.')),
            })
            .map(Allowance::label)
            .collect()
    }
}

impl Allowance {
    pub fn label(&self) -> String {
        match self {
            Self::Layers { label, .. } => label.clone(),
            Self::Edge { source, target } => format!("{source} -> {target}"),
        }
    }

    pub fn matches(
        &self,
        (source_feature, source_layer): (&str, &str),
        (target_feature, target_layer): (&str, &str),
    ) -> bool {
        match self {
            Allowance::Layers { source, target, .. } => {
                source == source_layer && target == target_layer
            }
            Allowance::Edge { source, target } => {
                source.split_once('.') == Some((source_feature, source_layer))
                    && target.split_once('.') == Some((target_feature, target_layer))
            }
        }
    }

    fn from_config(entry: &Value) -> Option<Self> {
        if let Some(label) = entry.as_str() {
            let (source, target) = label.split_once("->")?;
            return Some(Self::Layers {
                label: label.to_owned(),
                source: trim_python(source).to_owned(),
                target: trim_python(target).to_owned(),
            });
        }
        let side = |alias: &str, field: &str| entry[alias].as_str().or(entry[field].as_str());
        Some(Self::Edge {
            source: side("from", "source")?.to_owned(),
            target: side("to", "target")?.to_owned(),
        })
    }
}

/// Trim what Python's `\s` matches, which includes U+001C to U+001F.
fn trim_python(text: &str) -> &str {
    text.trim_matches(|character: char| {
        character.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&character)
    })
}

pub struct ImportGraphPolicy {
    pub include_type_checking: bool,
    pub transitive: bool,
    pub cycles: Vec<String>,
    pub ignore_type_checking_cycles: bool,
}

impl ImportGraphPolicy {
    fn from_config(section: &Value) -> Self {
        let cycles = if section.get("cycles").is_some_and(Value::is_array) {
            string_list(section.get("cycles"))
        } else {
            DEFAULT_CYCLE_SCOPES.map(str::to_owned).to_vec()
        };
        Self {
            include_type_checking: section["type_checking"].as_str() != Some("ignore"),
            transitive: section["transitive"].as_bool().unwrap_or(false),
            cycles,
            ignore_type_checking_cycles: section["type_checking_cycles"].as_str() == Some("ignore"),
        }
    }
}
