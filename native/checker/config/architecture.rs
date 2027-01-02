//! The `architecture` section the dependency rules read.
use super::schema::string_list;
use crate::checker::patterns::{ModulePattern, is_within};
use serde_json::Value;
use std::collections::{HashMap, VecDeque};

const DEFAULT_CYCLE_SCOPES: [&str; 3] = ["features", "layers", "siblings"];

/// The `third_party` key whose libraries every layer may import.
pub const EVERYWHERE: &str = "everywhere";

/// A library that `third_party` lists for modules, so no other module may import it.
pub struct ReservedLibrary {
    pub library: String,
    /// The `third_party` keys that list it.
    pub modules: Vec<String>,
    patterns: Vec<ModulePattern>,
}

impl ReservedLibrary {
    /// Whether `module` is one of the listed modules or lies below one.
    pub fn listed_for(&self, module: &str) -> bool {
        self.patterns.iter().any(|pattern| pattern.matches(module))
    }

    fn all(section: &Value, layers: &[Layer]) -> Result<Vec<Self>, String> {
        let mut found: Vec<Self> = Vec::new();
        for (key, libraries) in section.as_object().into_iter().flatten() {
            if key == EVERYWHERE || layers.iter().any(|layer| layer.name == *key) {
                continue;
            }
            for library in string_list(Some(libraries)) {
                let pattern = ModulePattern::new(&format!("{key}.**"))?;
                if let Some(entry) = found.iter_mut().find(|entry| entry.library == library) {
                    entry.modules.push(key.clone());
                    entry.patterns.push(pattern);
                } else {
                    found.push(Self {
                        library,
                        modules: vec![key.clone()],
                        patterns: vec![pattern],
                    });
                }
            }
        }
        Ok(found)
    }
}

pub struct OptionalImports {
    pub extra: String,
    pub entries: Vec<String>,
    pub imports: Vec<String>,
}

pub struct Architecture {
    pub optional_imports: Vec<OptionalImports>,
    /// The libraries `third_party` lists for modules.
    pub reserved: Vec<ReservedLibrary>,
    pub features: Option<Features>,
    pub shared: Vec<String>,
    pub composition_root: Vec<String>,
    pub wiring: Vec<ModulePattern>,
    pub layers: Vec<Layer>,
    /// The package beside the features whose children belong to the layer they are
    /// named after.
    layer_package: Option<String>,
    pub cross_feature: CrossFeature,
    pub import_graph: ImportGraphPolicy,
    /// `architecture.members`: a member path glob and the member globs it may import.
    pub members: Vec<(String, Vec<String>)>,
}

impl Architecture {
    pub fn from_config(section: &Value) -> Result<Self, String> {
        let wiring = string_list(section.get("wiring"))
            .iter()
            .map(|pattern| ModulePattern::new(pattern))
            .collect::<Result<_, _>>()?;
        let mut layers = section["layers"]
            .as_object()
            .into_iter()
            .flatten()
            .map(|(name, layer)| Layer::from_config(name, layer, &section["third_party"]))
            .collect::<Vec<_>>();
        if section["layer_access"] == "inherited" {
            inherit_access(&mut layers);
        }
        let shared = string_list(section.get("optional_import_entries"));
        Ok(Self {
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
            reserved: ReservedLibrary::all(&section["third_party"], &layers)?,
            layer_package: layer_package(section).map(str::to_owned),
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

    /// What `dependencies`, `exposes` and `layers` lack for an import between
    /// two features. Empty when they permit it.
    pub fn missing_grants(
        &self,
        (source_feature, source_layer): (&str, &str),
        (target_feature, target_layer): (&str, &str),
    ) -> Vec<MissingGrant> {
        let cross = &self.cross_feature;
        let mut missing = Vec::new();
        if !cross.depends_on(source_feature, target_feature) {
            missing.push(MissingGrant::Dependency);
        }
        if !listed(&cross.exposes, target_feature, target_layer) {
            missing.push(MissingGrant::Exposure);
        }
        if !self.may_import_layer(source_layer, target_layer) {
            missing.push(MissingGrant::Layer);
        }
        missing
    }

    pub fn permits_cross_feature(&self, source: (&str, &str), target: (&str, &str)) -> bool {
        self.cross_feature.allows(source, target) || self.missing_grants(source, target).is_empty()
    }

    pub fn may_import_layer(&self, source: &str, target: &str) -> bool {
        source == target
            || self
                .layer(source)
                .is_some_and(|layer| layer.may_depend_on.iter().any(|name| name == target))
    }

    /// Whether `module` in `layer` may import the external `name`. A module outside the
    /// layers may import every library that is not reserved.
    pub fn permits_library(&self, module: &str, layer: Option<&str>, name: &str) -> bool {
        let Some(reserved) = self.reservation(name) else {
            return layer
                .and_then(|layer| self.layer(layer))
                .is_none_or(|layer| layer.may_import(name));
        };
        reserved.listed_for(module)
            || layer
                .and_then(|layer| self.layer(layer)?.libraries.as_ref())
                .is_some_and(|libraries| {
                    libraries.iter().any(|library| {
                        is_within(library, &reserved.library) && is_within(name, library)
                    })
                })
    }

    /// Whether layers or features are declared, so every module needs a role.
    pub fn has_grid(&self) -> bool {
        !self.layers.is_empty() || self.features.is_some()
    }

    /// The layers that list the reserved `library` or a part of it.
    pub fn layers_listing(&self, library: &str) -> Vec<&str> {
        let lists = |layer: &&Layer| {
            let listed = layer.libraries.iter().flatten();
            listed.into_iter().any(|entry| is_within(entry, library))
        };
        let layers = self.layers.iter().filter(lists);
        layers.map(|layer| layer.name.as_str()).collect()
    }

    /// The most specific reserved library that `name` lies within.
    pub fn reservation(&self, name: &str) -> Option<&ReservedLibrary> {
        self.reserved
            .iter()
            .filter(|entry| is_within(name, &entry.library))
            .max_by_key(|entry| entry.library.len())
    }

    /// Every module prefix that places a layer. A setting wins over the layer name.
    pub fn layer_prefixes(&self) -> Vec<(String, &str)> {
        let features = self.features.as_ref().and_then(|spec| spec.root.as_deref());
        let mut prefixes: Vec<(String, &str)> = self
            .module_bindings()
            .map(|(prefix, layer)| (prefix.to_owned(), layer))
            .collect();
        for layer in &self.layers {
            let Some(package) = &self.layer_package else {
                break;
            };
            let prefix = format!("{package}.{}", layer.name);
            if features != Some(prefix.as_str())
                && !prefixes.iter().any(|(other, _)| *other == prefix)
            {
                prefixes.push((prefix, &layer.name));
            }
        }
        prefixes
    }

    /// The module prefixes `layer_modules` declares, in declaration order.
    pub fn module_bindings(&self) -> impl Iterator<Item = (&str, &str)> {
        self.layers.iter().flat_map(|layer| {
            layer
                .modules
                .iter()
                .map(|prefix| (prefix.as_str(), layer.name.as_str()))
        })
    }
}

/// Adds to each layer what the layers it lists may import. Keep the order in sync
/// with `ArchitectureConfig.inherited_layers`.
fn inherit_access(layers: &mut [Layer]) {
    let listed: HashMap<String, Vec<String>> = layers
        .iter()
        .map(|layer| (layer.name.clone(), layer.may_depend_on.clone()))
        .collect();
    for layer in layers {
        for entry in layer.may_depend_on.clone() {
            let mut reached = VecDeque::from([entry]);
            while let Some(current) = reached.pop_front() {
                for name in listed.get(&current).into_iter().flatten() {
                    if *name != layer.name && !layer.may_depend_on.contains(name) {
                        layer.may_depend_on.push(name.clone());
                        reached.push_back(name.clone());
                    }
                }
            }
        }
    }
}

/// The package that holds one child package or module per layer.
pub fn layer_package(section: &Value) -> Option<&str> {
    let above_features = || {
        let (package, _) = section["features"]["root"].as_str()?.rsplit_once('.')?;
        Some(package)
    };
    section["layer_root"].as_str().or_else(above_features)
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
    /// The libraries it may import; `None` for every library that is not reserved.
    pub libraries: Option<Vec<String>>,
}

impl Layer {
    fn from_config(name: &str, section: &Value, third_party: &Value) -> Self {
        let mut libraries = string_list(third_party.get(EVERYWHERE));
        for library in string_list(third_party.get(name)) {
            if !libraries.contains(&library) {
                libraries.push(library);
            }
        }
        let open = third_party.is_null() || third_party[name] == "any";
        Self {
            name: name.to_owned(),
            path: section["path"].as_str().map(str::to_owned),
            modules: string_list(section.get("modules")),
            may_depend_on: string_list(section.get("may_depend_on")),
            libraries: (!open).then_some(libraries),
        }
    }

    /// Whether the layer may import `name` when no module reserves it.
    fn may_import(&self, name: &str) -> bool {
        self.libraries
            .as_ref()
            .is_none_or(|libraries| libraries.iter().any(|library| is_within(name, library)))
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

/// A condition an import between two features does not meet.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum MissingGrant {
    /// The importing feature does not list the target in `dependencies`.
    Dependency,
    /// The target feature does not list the layer in `exposes`.
    Exposure,
    /// `layers` keeps the importing layer from the target layer.
    Layer,
}

/// Features with the names each one lists, in declaration order.
pub type FeatureLists = Vec<(String, Vec<String>)>;

pub struct CrossFeature {
    pub deny_by_default: bool,
    pub allow: Vec<Allowance>,
    /// The features each feature may import.
    pub dependencies: FeatureLists,
    /// The layers each feature offers to the features that depend on it.
    pub exposes: FeatureLists,
}

/// One entry of the cross-feature policy, as `meta/unused-allowance` counts it.
pub enum Grant<'a> {
    Allowance(&'a Allowance),
    Dependency { source: &'a str, target: &'a str },
    Exposure { feature: &'a str, layer: &'a str },
}

impl Grant<'_> {
    pub fn label(&self) -> String {
        match self {
            Self::Allowance(allowance) => allowance.label(),
            Self::Dependency { source, target } => format!("{source} -> {target}"),
            Self::Exposure { feature, layer } => format!("{feature}.{layer}"),
        }
    }

    pub fn matches(&self, source: (&str, &str), target: (&str, &str)) -> bool {
        match self {
            Self::Allowance(allowance) => allowance.matches(source, target),
            Self::Dependency {
                source: from,
                target: to,
            } => (*from, *to) == (source.0, target.0),
            Self::Exposure { feature, layer } => (*feature, *layer) == target,
        }
    }
}

fn feature_lists(section: &Value) -> FeatureLists {
    section
        .as_object()
        .into_iter()
        .flatten()
        .map(|(feature, names)| (feature.clone(), string_list(Some(names))))
        .collect()
}

fn names_of<'a>(lists: &'a FeatureLists, feature: &str) -> &'a [String] {
    lists
        .iter()
        .find(|(name, _)| name == feature)
        .map_or(&[], |(_, names)| names)
}

fn listed(lists: &FeatureLists, feature: &str, name: &str) -> bool {
    names_of(lists, feature).iter().any(|entry| entry == name)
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
            dependencies: feature_lists(&section["dependencies"]),
            exposes: feature_lists(&section["exposes"]),
        }
    }

    /// Whether features declare what they use and offer instead of layer pairs.
    pub fn by_feature(&self) -> bool {
        !(self.dependencies.is_empty() && self.exposes.is_empty())
    }

    pub fn depends_on(&self, source: &str, target: &str) -> bool {
        listed(&self.dependencies, source, target)
    }

    pub fn dependencies_of(&self, feature: &str) -> &[String] {
        names_of(&self.dependencies, feature)
    }

    pub fn exposed_by(&self, feature: &str) -> &[String] {
        names_of(&self.exposes, feature)
    }

    /// Every entry with its key below `cross_feature`.
    pub fn grants(&self) -> Vec<(String, Grant<'_>)> {
        let allow = self
            .allow
            .iter()
            .enumerate()
            .map(|(index, entry)| (format!("allow[{index}]"), Grant::Allowance(entry)));
        let dependencies = self.dependencies.iter().flat_map(|(source, targets)| {
            targets.iter().enumerate().map(move |(index, target)| {
                let key = format!("dependencies.{source}[{index}]");
                (key, Grant::Dependency { source, target })
            })
        });
        let exposes = self.exposes.iter().flat_map(|(feature, layers)| {
            layers.iter().enumerate().map(move |(index, layer)| {
                let key = format!("exposes.{feature}[{index}]");
                (key, Grant::Exposure { feature, layer })
            })
        });
        allow.chain(dependencies).chain(exposes).collect()
    }

    fn allows(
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
