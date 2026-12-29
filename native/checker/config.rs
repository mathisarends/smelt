//! The configuration loader and the resolved policy the core runs with.
pub mod architecture;
pub(crate) mod architecture_file;
pub(crate) mod compose;
pub(crate) mod discovery;
pub mod errors;
mod extend;
mod extensions;
pub mod load;
pub mod models;
pub(crate) mod paths;
mod policy_format;
pub mod schema;
mod semantics;
pub(crate) mod workspace;
pub mod yaml;

use super::activation::{Declared, declared};
use architecture::Architecture;
use schema::string_list;
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

pub type RuleMap = BTreeMap<String, RuleSetting>;

pub struct Request {
    pub plans: Vec<super::project_rules::Plan>,
    pub root: PathBuf,
    /// The loaded config file.
    pub config_path: PathBuf,
    /// The file that declared each explicitly set key, for composed configs.
    pub origins: BTreeMap<String, String>,
    pub select: Vec<String>,
    pub strict_coverage: bool,
    pub project: Project,
    pub architecture: Architecture,
    pub tests: TestPolicy,
    pub contracts: BTreeMap<String, Contract>,
    /// `architecture.canonical_exports`: a definition and its supported public export.
    pub canonical_exports: BTreeMap<String, String>,
    pub project_policy: Policy,
    pub forbidden_names: Vec<String>,
    pub file_naming: FileNaming,
    pub rule_layers: Vec<RuleMap>,
    /// The file of each rule layer, parallel to `rule_layers`.
    pub rule_sources: Vec<String>,
    /// How many rule layers come from bases, before the project's own.
    pub inherited_layers: usize,
    /// The max of the root `meta/uncovered-package-facade` entry, else 2.
    pub max_uncovered_facade_callers: usize,
    /// The max of the root `docs/excess-instruction-words` entry.
    pub max_instruction_words: Option<u64>,
    pub max_paragraph_words: Option<u64>,
    pub document_targets: Vec<String>,
    pub ignore_entries: Vec<IgnoreEntry>,
    /// The top-level packages of the workspace root (`""`) and of each member.
    pub workspace_packages: BTreeMap<String, Vec<String>>,
    /// The architecture of each workspace member: its own, with the root's import
    /// graph; a member without one has the root's import graph only.
    pub member_architectures: BTreeMap<String, Architecture>,
    /// The rules of each member's own config, by member path.
    pub member_rules: Vec<(String, RuleMap)>,
    /// The rules whose policy the configuration declares.
    pub declared_policies: Vec<Declared>,
}

impl Request {
    /// The declaring file for a composed policy, relative to the project when possible.
    pub fn policy_source(&self, key: &str) -> String {
        let path = compose::source_for(&self.origins, key)
            .map_or_else(|| self.config_path.clone(), |source| self.root.join(source));
        paths::posix(path.strip_prefix(&self.root).unwrap_or(&path))
    }

    /// Load `config` and resolve the policy for the selected rules.
    pub fn load(config: &Path, select: Vec<String>) -> Result<Self, String> {
        let loaded = load::load_config(config).map_err(|error| error.render())?;
        Self::from_loaded(&loaded, select)
    }

    /// Resolve the policy of a loaded configuration for the selected rules.
    pub fn from_loaded(loaded: &load::LoadedConfig, select: Vec<String>) -> Result<Self, String> {
        let policy = &loaded.config;
        let structure = &policy["__structure__"];
        let root = loaded.path.parent().unwrap_or(&loaded.path).to_path_buf();
        let exclusions: Vec<Exclusion> = policy["project"]["exclude"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|entry| {
                let path = entry.as_str().or_else(|| entry["path"].as_str())?;
                Some(Exclusion {
                    path: path.to_owned(),
                    reason: entry["reason"].as_str().map(str::to_owned),
                })
            })
            .collect();
        let exclude = exclusions.iter().map(|entry| entry.path.clone()).collect();
        let mut contracts = BTreeMap::new();
        for (name, contract) in structure["contracts"].as_object().into_iter().flatten() {
            contracts.insert(
                name.clone(),
                Contract {
                    pattern: contract["match"].as_str().unwrap_or_default().to_owned(),
                    override_order: contract["__override_order__"].as_u64().unwrap_or_default(),
                    style_override: contract["__style_override__"] == Value::Bool(true),
                    style_location: contract["__style_location__"].as_str().map(str::to_owned),
                    required: string_list(contract.get("required")),
                    require_public: contract["require_public"] != false,
                    public: contract
                        .get("public")
                        .filter(|value| !value.is_null())
                        .map(|value| string_list(Some(value))),
                    public_by_consumer: contract["public_by_consumer"]
                        .as_object()
                        .into_iter()
                        .flatten()
                        .map(|(consumer, allowed)| EntryPolicy {
                            consumer: consumer.clone(),
                            allowed: string_list(Some(allowed)),
                            key: format!("{}.public_by_consumer.{consumer}", package_key(name)),
                        })
                        .collect(),
                    symbols: contract["symbols"]
                        .as_object()
                        .into_iter()
                        .flatten()
                        .flat_map(|(entry, consumers)| {
                            consumers.as_object().into_iter().flatten().map(
                                move |(consumer, allowed)| {
                                    let package_key = package_key(name);
                                    SymbolPolicy {
                                        entry: entry.clone(),
                                        consumer: consumer.clone(),
                                        allowed: string_list(Some(allowed)),
                                        key: format!("{package_key}.symbols.{entry}.{consumer}"),
                                    }
                                },
                            )
                        })
                        .collect(),
                    min_imports_to_bundle: limit(&contract["min_imports_to_bundle"]),
                    min_importers_to_export: limit(&contract["min_importers_to_export"]),
                    count_tests: contract["count_tests"].as_bool().unwrap_or(false),
                    mirrored_test_access: contract["test_access"] == "mirrored",
                    public_symbols: contract["public_symbols"]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .enumerate()
                        .map(|(index, entry)| PublicSymbols {
                            names: string_list(entry.get("names")),
                            key: format!("{}.public_symbols[{index}]", package_key(name)),
                        })
                        .collect(),
                    rules: rule_map(&contract["rules"])?,
                    policy: Policy::from_value(contract),
                },
            );
        }
        let rule_layers = load::rule_layers(policy)
            .into_iter()
            .map(rule_map)
            .collect::<Result<_, _>>()?;
        let ignore_entries = policy["ignore"]
            .as_array()
            .into_iter()
            .flatten()
            .enumerate()
            .map(|(index, entry)| IgnoreEntry {
                rule: entry["rule"].as_str().unwrap_or_default().to_owned(),
                modules: string_list(entry.get("modules")),
                paths: string_list(entry.get("paths")),
                reason: entry["reason"].as_str().unwrap_or_default().to_owned(),
                key: policy["__ignore_keys__"][index]
                    .as_str()
                    .map_or_else(|| format!("ignore[{index}]"), str::to_owned),
            })
            .collect();
        // Both spellings may be set; the name is read last, so it wins.
        let max_uncovered_facade_callers = [
            "meta/uncovered-package-facade",
            "meta/uncovered-package-facade",
        ]
        .iter()
        .rev()
        .find_map(|key| policy["rules"][*key]["max"].as_u64())
        .and_then(|limit| usize::try_from(limit).ok())
        .unwrap_or(2);
        let max_instruction_words =
            policy["rules"]["docs/excess-instruction-words"]["max"].as_u64();
        Ok(Self {
            root,
            config_path: loaded.path.clone(),
            plans: loaded.plans.clone(),
            origins: loaded.origins.clone(),
            rule_sources: loaded.rule_sources.clone(),
            inherited_layers: loaded.inherited_layers(),
            max_uncovered_facade_callers,
            max_instruction_words,
            max_paragraph_words: policy["rules"]["docs/excess-paragraph-words"]["max"].as_u64(),
            document_targets: Vec::new(),
            select,
            strict_coverage: load::strict_coverage(policy),
            project: Project {
                instructions: max_instruction_words.is_some(),
                markdown: string_list(policy["docs"].get("markdown")),
                document_budgets: serde_json::from_value(policy["docs"]["budgets"].clone())
                    .map_err(|error| error.to_string())?,
                root_packages: string_list(policy["project"].get("root_packages")),
                source_roots: string_list(policy["project"].get("source_roots")),
                test_roots: string_list(policy["project"].get("test_roots")),
                exclude,
                exclusions,
                python_version: policy["project"]["python_version"]
                    .as_str()
                    .map(str::to_owned),
                uv_workspace: policy["project"]["workspace"] == "uv",
                workspace_layout: policy["project"]["workspace_layout"]
                    .as_str()
                    .map(str::to_owned),
            },
            architecture: scoped_architecture(loaded, &policy["architecture"], None)?,
            member_architectures: member_architectures(loaded)?,
            member_rules: policy["members"]
                .as_object()
                .into_iter()
                .flatten()
                .map(|(path, member)| Ok((path.clone(), rule_map(&member["rules"])?)))
                .collect::<Result<_, String>>()?,
            workspace_packages: policy["__workspace_packages__"]
                .as_object()
                .into_iter()
                .flatten()
                .map(|(path, packages)| (path.clone(), string_list(Some(packages))))
                .collect(),
            tests: TestPolicy::from_config(policy),
            contracts,
            canonical_exports: structure["canonical_exports"]
                .as_object()
                .into_iter()
                .flatten()
                .filter_map(|(symbol, export)| Some((symbol.clone(), export.as_str()?.to_owned())))
                .collect(),
            project_policy: Policy::from_value(structure),
            forbidden_names: string_list(structure.get("forbidden_names")),
            file_naming: FileNaming {
                yaml_extension: structure["file_naming"]["yaml_extension"]
                    .as_str()
                    .map(str::to_owned),
                compose_basename: structure["file_naming"]["compose_basename"]
                    .as_str()
                    .map(str::to_owned),
            },
            rule_layers,
            ignore_entries,
            declared_policies: declared(policy),
        })
    }
}

fn limit(value: &Value) -> Option<usize> {
    value.as_u64().and_then(|value| usize::try_from(value).ok())
}

/// Expansion fills in each layer's default. Retain its origin only for layers
/// that did not declare a third-party policy and inherit from another file.
fn scoped_architecture(
    loaded: &load::LoadedConfig,
    section: &Value,
    member: Option<&str>,
) -> Result<Architecture, String> {
    let mut architecture = Architecture::from_config(section)?;
    architecture.source = loaded
        .architecture_sources
        .get(member.unwrap_or_default())
        .cloned();
    if let Some(source) = &mut architecture.source {
        let root = loaded.path.parent().unwrap_or(&loaded.path);
        let file = Path::new(&source.path);
        source.path = paths::posix(file.strip_prefix(root).unwrap_or(file));
    }
    let Some(source) = loaded.origins.get("architecture.default_third_party") else {
        return Ok(architecture);
    };
    let prefix = member.map_or_else(String::new, |path| format!("members.{path}."));
    if member.is_none() && Path::new(source) == loaded.path
        || member.is_some()
            && loaded
                .origins
                .contains_key(&format!("{prefix}architecture.default_third_party"))
    {
        return Ok(architecture);
    }
    let root = loaded.path.parent().unwrap_or(&loaded.path);
    let path = Path::new(source);
    for layer in &mut architecture.layers {
        let key = format!("{prefix}architecture.third_party.{}", layer.name);
        if layer.third_party.deny_by_default && !loaded.origins.contains_key(&key) {
            layer.third_party.default_source =
                Some(paths::posix(path.strip_prefix(root).unwrap_or(path)));
        }
    }
    Ok(architecture)
}

/// Local architecture belongs to the member; only the import graph is the root's.
fn member_architectures(
    loaded: &load::LoadedConfig,
) -> Result<BTreeMap<String, Architecture>, String> {
    let policy = &loaded.config;
    let import_graph = &policy["architecture"]["import_graph"];
    policy["__workspace_packages__"]
        .as_object()
        .into_iter()
        .flatten()
        .map(|(path, _)| path)
        .filter(|path| !path.is_empty())
        .map(|path| {
            let mut local = match &policy["members"][path.as_str()]["architecture"] {
                Value::Object(architecture) => architecture.clone(),
                _ => Map::new(),
            };
            local.insert("import_graph".to_owned(), import_graph.clone());
            Ok((
                path.clone(),
                scoped_architecture(loaded, &Value::Object(local), Some(path))?,
            ))
        })
        .collect()
}

impl Request {
    /// Enable architecture/uncovered-source for one run, as `--strict-coverage` does.
    pub fn force_strict_coverage(&mut self) -> Result<(), String> {
        if !self.strict_coverage {
            self.rule_layers
                .push(rule_map(&json!({"architecture/uncovered-source": "on"}))?);
            self.strict_coverage = true;
        }
        Ok(())
    }
}

fn rule_map(rules: &Value) -> Result<RuleMap, String> {
    if rules.is_null() {
        return Ok(RuleMap::new());
    }
    serde_json::from_value(rules.clone()).map_err(|error| error.to_string())
}

pub struct Project {
    pub instructions: bool,
    pub markdown: Vec<String>,
    pub document_budgets: BTreeMap<String, u64>,
    pub root_packages: Vec<String>,
    pub source_roots: Vec<String>,
    pub test_roots: Vec<String>,
    pub exclude: Vec<String>,
    /// The `project.exclude` entries with the reason a `{path, reason}` entry gives.
    pub exclusions: Vec<Exclusion>,
    pub python_version: Option<String>,
    /// `project.workspace: uv`: the root analyzes its declared uv workspace members.
    pub uv_workspace: bool,
    pub workspace_layout: Option<String>,
}

/// One `project.exclude` entry.
pub struct Exclusion {
    pub path: String,
    pub reason: Option<String>,
}

/// The canonical YAML spellings of `style.file_naming`.
pub struct FileNaming {
    pub yaml_extension: Option<String>,
    pub compose_basename: Option<String>,
}

impl FileNaming {
    /// Whether the policy names YAML files, which makes them part of a check.
    pub fn checks_yaml(&self) -> bool {
        self.yaml_extension.is_some() || self.compose_basename.is_some()
    }
}

/// An issue reference or a link, as `rules.tests/missing-skip-reason.reason_pattern` defaults to.
pub const DEFAULT_SKIP_REASON_PATTERN: &str = r"#\d+|https?://\S+";

/// The `tests` section and the project-wide patch limit.
pub struct TestPolicy {
    /// `mirror` or `none`.
    pub layout: String,
    pub mirror: String,
    pub mirror_exclude: Vec<String>,
    pub mirror_suffixes: bool,
    pub quality_exclude: Vec<String>,
    pub forbidden_mock_paths: Vec<String>,
    pub assertion_helpers: Vec<String>,
    pub timeout_helpers: Vec<String>,
    /// What a quarantine reason must match, such as an issue reference (tests/missing-skip-reason).
    pub skip_reason_pattern: String,
    pub expected_values: bool,
    pub max_string_length: Option<usize>,
    pub repeated_cleanup_min_tests: Option<usize>,
    pub polling_loops: bool,
    pub exception_loops: bool,
    pub duplicate_test_double_min_modules: usize,
    pub max_patches_per_test: Option<u64>,
}

impl TestPolicy {
    fn from_config(policy: &Value) -> Self {
        let tests = &policy["tests"];
        let rules = &policy["rules"];
        Self {
            layout: tests["layout"].as_str().unwrap_or("none").to_owned(),
            mirror: tests["mirror"]
                .as_str()
                .unwrap_or("{path}/test_{module}.py")
                .to_owned(),
            mirror_exclude: string_list(tests.get("mirror_exclude")),
            mirror_suffixes: tests["mirror_suffixes"].as_bool().unwrap_or(false),
            quality_exclude: string_list(tests.get("quality_exclude")),
            forbidden_mock_paths: string_list(tests.get("forbidden_mock_paths")),
            assertion_helpers: string_list(tests.get("assertion_helpers")),
            timeout_helpers: string_list(tests.get("timeout_helpers")),
            skip_reason_pattern: tests["skip_reason_pattern"]
                .as_str()
                .unwrap_or(DEFAULT_SKIP_REASON_PATTERN)
                .to_owned(),
            expected_values: tests["expected_values"].as_bool().unwrap_or(false),
            max_string_length: limit(&tests["max_string_length"]),
            repeated_cleanup_min_tests: limit(&tests["repeated_cleanup"]["min_tests"]),
            polling_loops: tests["polling_loops"].as_bool().unwrap_or(false),
            exception_loops: tests["exception_loops"].as_bool().unwrap_or(false),
            duplicate_test_double_min_modules: tests["duplicate_test_double_min_modules"]
                .as_u64()
                .and_then(|value| usize::try_from(value).ok())
                .unwrap_or(3),
            max_patches_per_test: rules["tests/excess-patches"]["max"].as_u64(),
        }
    }
}

/// The configuration key of a package contract, inside a workspace member if any.
fn package_key(name: &str) -> String {
    name.split_once(':').map_or_else(
        || format!("architecture.packages.{name}"),
        |(member, contract)| format!("members.{member}.architecture.packages.{contract}"),
    )
}

/// `public_symbols`: names outside callers use that the analysis cannot see.
pub struct PublicSymbols {
    /// Relative to the package: `module.symbol`, `module.Class.member` or a name
    /// the package initializer defines.
    pub names: Vec<String>,
    pub key: String,
}

pub struct EntryPolicy {
    pub consumer: String,
    pub allowed: Vec<String>,
    pub key: String,
}

pub struct SymbolPolicy {
    pub entry: String,
    pub consumer: String,
    pub allowed: Vec<String>,
    pub key: String,
}

/// At equal package depth, v4 prefers more literal segments, then the later entry.
pub fn override_priority(
    package: &str,
    pattern: &str,
    order: u64,
) -> (usize, std::cmp::Reverse<usize>, u64) {
    let wildcards = if order > 0 {
        pattern.matches('*').count()
    } else {
        0
    };
    (package.len(), std::cmp::Reverse(wildcards), order)
}

pub struct Contract {
    pub public_by_consumer: Vec<EntryPolicy>,
    pub symbols: Vec<SymbolPolicy>,
    pub pattern: String,
    pub style_override: bool,
    pub override_order: u64,
    /// Where the style part of the contract is configured, if not `overrides.<name>`.
    pub style_location: Option<String>,
    pub required: Vec<String>,
    /// Public entry points relative to the package; `None` leaves it unrestricted.
    pub public: Option<Vec<String>>,
    pub require_public: bool,
    pub min_imports_to_bundle: Option<usize>,
    pub min_importers_to_export: Option<usize>,
    pub count_tests: bool,
    /// `test_access: mirrored`: tests mirroring a module count as inside the package.
    pub mirrored_test_access: bool,
    pub public_symbols: Vec<PublicSymbols>,
    pub rules: RuleMap,
    pub policy: Policy,
}

/// The policy options one scope sets; options left unset are absent.
pub struct Policy {
    values: Map<String, Value>,
}

impl Policy {
    fn from_value(policy: &Value) -> Self {
        let values = models::POLICY_FIELDS
            .iter()
            .chain(&models::RULE_LIMITS)
            .filter_map(|name| {
                let value = policy.get(*name).filter(|value| !value.is_null())?;
                Some(((*name).to_owned(), value.clone()))
            })
            .collect();
        Self { values }
    }

    pub fn option(&self, name: &str) -> Option<&Value> {
        self.values.get(name)
    }
}

#[derive(Deserialize)]
#[serde(untagged)]
pub enum RuleSetting {
    Switch(String),
    Override { state: Option<String> },
}

impl RuleSetting {
    /// The state an entry sets; `None` when it only sets the rule's limit.
    pub fn value(&self) -> Option<&str> {
        match self {
            Self::Switch(value) => Some(value),
            Self::Override { state } => state.as_deref(),
        }
    }
}

pub struct IgnoreEntry {
    pub rule: String,
    pub modules: Vec<String>,
    pub paths: Vec<String>,
    pub reason: String,
    /// Where the entry is declared: `ignore[0]`, or `members.<path>.ignore[0]`.
    pub key: String,
}
