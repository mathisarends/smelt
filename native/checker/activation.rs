//! Which policy enables each rule, as `smelt.rules.activation.POLICIES`.
//!
//! The generated catalog carries each activation's option and whether its
//! policy is required; a test keeps this table in step with it.
use super::config::architecture::{EVERYWHERE, layer_package};
use serde_json::{Value, json};

/// What declares a rule's policy.
#[derive(Clone, Copy)]
enum Condition {
    /// A condition on the whole configuration.
    Config(fn(&Value) -> bool),
    /// An option under style or in any contract, and which of its values
    /// declare the policy.
    Option(&'static str, fn(&Value) -> bool),
}

/// `PolicyActivation`: the policy a rule reads.
pub struct Activation {
    /// False when built-in defaults let the rule run without its policy.
    pub required: bool,
    condition: Condition,
}

impl Activation {
    /// The rule's activation; `None` for a rule no policy enables.
    pub fn of(code: &str) -> Option<&'static Self> {
        POLICIES
            .iter()
            .find(|(policy, _)| *policy == code)
            .map(|(_, activation)| activation)
    }

    /// The structure or contract option whose scope limits the activation.
    pub fn option(&self) -> Option<&'static str> {
        match self.condition {
            Condition::Config(_) => None,
            Condition::Option(option, _) => Some(option),
        }
    }

    /// Whether a configuration declares the policy.
    fn matches(&self, config: &Value) -> bool {
        match self.condition {
            Condition::Config(matches) => matches(config),
            Condition::Option(option, accept) => {
                policies(config).any(|policy| accept(&policy[option]))
            }
        }
    }

    /// Whether the root declares the policy: an option only under its style.
    fn root_declares(&self, root: &Value) -> bool {
        match self.condition {
            Condition::Config(matches) => matches(root),
            Condition::Option(option, accept) => accept(&root["__structure__"][option]),
        }
    }
}

/// Where a declared policy enables its rule.
pub enum Scope {
    /// Everywhere, at the level of the root rules.
    Root,
    /// Only in the named contracts, whose style override sets the option.
    Overrides(Vec<String>),
}

/// How the rules entries decide a rule: an individual entry or a broad `off`.
pub struct Named {
    /// In the root rules.
    pub root: bool,
    /// In the rules of a workspace member or a package contract.
    pub scoped: bool,
}

/// A rule whose policy the configuration declares.
pub struct Declared {
    pub code: &'static str,
    /// Whether the root declares the policy itself.
    root: bool,
    scope: Scope,
}

impl Declared {
    /// Where the policy enables its rule; nowhere once an entry decides it.
    pub fn enables(&self, named: &Named) -> Option<&Scope> {
        // A member or package exception leaves the root's policy in effect elsewhere.
        if named.root || (named.scoped && !self.root) {
            None
        } else {
            Some(&self.scope)
        }
    }
}

/// Whether a rule needs a policy that nothing in the configuration declares.
pub fn lacks_policy(code: &str, declared: &[Declared]) -> bool {
    Activation::of(code).is_some_and(|activation| activation.required)
        && !declared.iter().any(|policy| policy.code == code)
}

/// `RuleSettings._declared_enablements` before the rules entries: each policy the
/// root or a member architecture declares.
///
/// Built-in defaults would let an optional policy's rule check every package,
/// so a policy set only in style overrides enables it in those overrides.
pub fn declared(config: &Value) -> Vec<Declared> {
    let root = config.get("__workspace_base__").unwrap_or(config);
    let members = member_policies(config);
    POLICIES
        .iter()
        .filter(|(_, activation)| {
            activation.matches(config) || members.iter().any(|member| activation.matches(member))
        })
        .map(|(code, activation)| {
            let root = activation.root_declares(root);
            let scope = match activation.condition {
                Condition::Option(option, accept) if !root && !activation.required => {
                    Scope::Overrides(
                        contracts(config)
                            .filter(|(_, contract)| accept(&contract[option]))
                            .map(|(name, _)| name.clone())
                            .collect(),
                    )
                }
                _ => Scope::Root,
            };
            Declared { code, root, scope }
        })
        // Version 5 enabled facade coverage unless the project disabled it.
        .chain((config["version"] == 5).then_some(Declared {
            code: "meta/uncovered-package-facade",
            root: true,
            scope: Scope::Root,
        }))
        .collect()
}

/// `architecture_scopes(config)[1:]`: each workspace member's architecture as
/// a config whose architecture it is, by member path.
fn member_policies(config: &Value) -> Vec<Value> {
    let Some(packages) = config
        .get("__workspace_packages__")
        .and_then(Value::as_object)
        .filter(|packages| !packages.is_empty())
    else {
        return Vec::new();
    };
    let mut paths: Vec<&String> = packages.keys().filter(|path| !path.is_empty()).collect();
    paths.sort();
    paths
        .into_iter()
        .map(|path| {
            let mut architecture = config["members"]
                .get(path)
                .and_then(|member| member.get("architecture"))
                .filter(|architecture| !architecture.is_null())
                .cloned()
                .unwrap_or_else(|| json!({}));
            architecture["import_graph"] = config["architecture"]["import_graph"].clone();
            let mut scoped = config.clone();
            scoped["architecture"] = architecture;
            scoped
        })
        .collect()
}

fn is_set(value: &Value) -> bool {
    !value.is_null()
}

/// Python truthiness of a configuration value.
fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(flag) => *flag,
        Value::Number(number) => number.as_f64().is_some_and(|number| number != 0.0),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(entries) => !entries.is_empty(),
    }
}

/// The policies an option-based activation reads: style, then every contract.
fn policies(config: &Value) -> impl Iterator<Item = &Value> {
    std::iter::once(&config["__structure__"]).chain(contracts(config).map(|(_, contract)| contract))
}

fn contracts(config: &Value) -> impl Iterator<Item = (&String, &Value)> {
    config["__structure__"]["contracts"]
        .as_object()
        .into_iter()
        .flatten()
}

fn layers(config: &Value) -> impl Iterator<Item = &Value> {
    config["architecture"]["layers"]
        .as_object()
        .into_iter()
        .flat_map(|layers| layers.values())
}

fn max_instruction_words(config: &Value) -> bool {
    config["rules"]["docs/excess-instruction-words"]
        .get("max")
        .is_some_and(|max| !max.is_null())
}

fn max_patches_per_test(config: &Value) -> bool {
    let rules = &config["rules"];
    rules["tests/excess-patches"]
        .get("max")
        .is_some_and(|max| !max.is_null())
}

const fn config(matches: fn(&Value) -> bool) -> Activation {
    Activation {
        required: true,
        condition: Condition::Config(matches),
    }
}

const fn option(name: &'static str, accept: fn(&Value) -> bool) -> Activation {
    Activation {
        required: true,
        condition: Condition::Option(name, accept),
    }
}

/// An option whose rule also runs on built-in defaults.
const fn optional(name: &'static str, accept: fn(&Value) -> bool) -> Activation {
    Activation {
        required: false,
        condition: Condition::Option(name, accept),
    }
}

/// Whether `third_party` lists libraries for a module, which reserves them.
fn reserves_libraries(architecture: &Value) -> bool {
    architecture["third_party"]
        .as_object()
        .into_iter()
        .flatten()
        .any(|(key, libraries)| {
            key != EVERYWHERE && architecture["layers"].get(key).is_none() && truthy(libraries)
        })
}

/// `ImportsConfig.declares_cycles`: whether a file names cycle scopes itself.
fn declares_cycles(config: &Value) -> bool {
    let graph = &config["architecture"]["import_graph"];
    truthy(&graph["cycles"])
        && graph["__set__"]
            .as_array()
            .is_some_and(|set| set.iter().any(|key| key == "cycles"))
}

const PROJECT_RULES: Activation = config(|config| truthy(&config["extensions"]));

static POLICIES: [(&str, Activation); 55] = [
    ("meta/unknown-project-rule-package", PROJECT_RULES),
    ("meta/unused-project-rule-exclusion", PROJECT_RULES),
    ("meta/empty-project-rule-scope", PROJECT_RULES),
    ("meta/empty-project-rule-target", PROJECT_RULES),
    (
        "docs/excess-document-words",
        config(|config| truthy(&config["docs"]["prose_budgets"])),
    ),
    (
        "docs/forbidden-document",
        config(|config| truthy(&config["docs"]["allow"])),
    ),
    (
        "layout/file-name-convention",
        config(|config| {
            let naming = &config["__structure__"]["file_naming"];
            is_set(&naming["yaml_extension"]) || is_set(&naming["compose_basename"])
        }),
    ),
    (
        "layout/forbidden-directory",
        config(|config| truthy(&config["project"]["forbidden_directories"])),
    ),
    (
        "layout/workspace-layout-convention",
        config(|config| {
            config["project"]["workspace"] == "uv" && is_set(&config["project"]["workspace_layout"])
        }),
    ),
    (
        "architecture/forbidden-importer",
        config(|config| reserves_libraries(&config["architecture"])),
    ),
    (
        "api/forbidden-symbol-import",
        config(|config| contracts(config).any(|(_, contract)| truthy(&contract["symbols"]))),
    ),
    (
        "architecture/eager-optional-import",
        config(|config| truthy(&config["architecture"]["optional_imports"])),
    ),
    (
        "architecture/forbidden-layer-dependency",
        config(|config| truthy(&config["architecture"]["layers"])),
    ),
    (
        "architecture/cross-feature-import",
        config(|config| is_set(&config["architecture"]["features"])),
    ),
    (
        "architecture/shared-imports-feature",
        config(|config| {
            truthy(&config["architecture"]["shared"])
                || layers(config).any(|layer| truthy(&layer["modules"]))
                || (layers(config).next().is_some()
                    && layer_package(&config["architecture"]).is_some())
        }),
    ),
    (
        "architecture/composition-root-leak",
        config(|config| {
            truthy(&config["architecture"]["composition_root"])
                || truthy(&config["architecture"]["wiring"])
        }),
    ),
    (
        "architecture/import-cycle",
        Activation {
            required: false,
            condition: Condition::Config(declares_cycles),
        },
    ),
    (
        "api/forbidden-module-import",
        config(|config| contracts(config).any(|(_, contract)| is_set(&contract["public"]))),
    ),
    (
        "api/excess-package-import-paths",
        config(|config| {
            contracts(config).any(|(_, contract)| is_set(&contract["min_imports_to_bundle"]))
        }),
    ),
    (
        "api/missing-facade-export",
        config(|config| {
            contracts(config).any(|(_, contract)| is_set(&contract["min_importers_to_export"]))
        }),
    ),
    (
        "complexity/excess-module-imports",
        optional("module_import_exemptions", is_set),
    ),
    (
        "modeling/anonymous-dict-return",
        optional("anonymous_dict_min_keys", is_set),
    ),
    (
        "architecture/member-boundary",
        config(|config| truthy(&config["architecture"]["members"])),
    ),
    (
        "architecture/undeclared-member-dependency",
        config(|config| config["project"]["workspace"] == "uv"),
    ),
    (
        "layout/module-name-convention",
        config(|config| {
            truthy(&config["__structure__"]["forbidden_names"])
                || policies(config).any(|policy| policy["private_modules"] == "forbid")
        }),
    ),
    (
        "modeling/forbidden-class-affix",
        optional("forbidden_class_affixes", is_set),
    ),
    (
        "api/missing-required-module",
        config(|config| {
            contracts(config)
                .any(|(_, contract)| truthy(&contract["required"]) || truthy(&contract["public"]))
        }),
    ),
    ("layout/import-style-convention", option("imports", is_set)),
    (
        "layout/module-docstring-convention",
        option("module_docstrings", |value| {
            value == "forbid" || value == "require"
        }),
    ),
    (
        "modeling/discriminator-name-convention",
        option("discriminator_name", is_set),
    ),
    (
        "modeling/misplaced-discriminator",
        option("discriminator_position", is_set),
    ),
    (
        "layout/module-logger-name-convention",
        option("module_logger_name", is_set),
    ),
    (
        "layout/forbidden-comment",
        option("comments", |value| value == "forbid"),
    ),
    (
        "layout/forbidden-docstring",
        option("docstrings", |value| {
            value == "interfaces" || value == "forbid"
        }),
    ),
    (
        "typing/forbidden-future-annotations",
        option("future_annotations", |value| {
            value == "forbid" || value == "when-needed"
        }),
    ),
    (
        "typing/redundant-future-annotations",
        option("future_annotations", |value| value == "when-needed"),
    ),
    (
        "idioms/prefer-match-type-dispatch",
        option("type_dispatch", |value| {
            !value.is_null() && value["style"] == "match"
        }),
    ),
    (
        "visibility/prefer-private-symbol",
        optional("public_attribute_boundary", is_set),
    ),
    (
        "visibility/foreign-private-access",
        optional("private_attribute_boundary", is_set),
    ),
    (
        "complexity/excess-attribute-depth",
        optional("navigation", is_set),
    ),
    (
        "modeling/str-enum-value-convention",
        optional("str_enum_values", is_set),
    ),
    (
        "modeling/missing-dataclass-option",
        option("dataclass_options", is_set),
    ),
    (
        "api/prefer-facade-import",
        optional("third_party_reexports", truthy),
    ),
    (
        "modeling/prefer-project-base-class",
        option("bases", is_set),
    ),
    ("modeling/prefer-domain-exception", option("errors", is_set)),
    (
        "api/reexport-convention",
        optional("reexports", |value| value == "all" || value == "alias"),
    ),
    (
        "tests/misplaced-test",
        config(|config| config["tests"]["layout"] == "mirror"),
    ),
    (
        "tests/forbidden-mock",
        config(|config| truthy(&config["tests"]["forbidden_mock_paths"])),
    ),
    ("tests/excess-patches", config(max_patches_per_test)),
    (
        "docs/excess-instruction-words",
        config(max_instruction_words),
    ),
    (
        "tests/missing-case-id",
        Activation {
            required: false,
            condition: Condition::Config(|config| is_set(&config["tests"]["max_string_length"])),
        },
    ),
    (
        "tests/parameter-dependent-branch",
        Activation {
            required: false,
            condition: Condition::Config(|config| is_set(&config["tests"]["expected_values"])),
        },
    ),
    (
        "tests/inline-cleanup",
        Activation {
            required: false,
            condition: Condition::Config(|config| is_set(&config["tests"]["repeated_cleanup"])),
        },
    ),
    (
        "tests/unbounded-wait",
        Activation {
            required: false,
            condition: Condition::Config(|config| config["tests"]["polling_loops"] == true),
        },
    ),
    (
        "tests/independent-case-loop",
        Activation {
            required: false,
            condition: Condition::Config(|config| config["tests"]["exception_loops"] == true),
        },
    ),
];

#[cfg(test)]
mod tests {
    use super::{Activation, Named, Scope, declared};
    use crate::checker::CATALOG;
    use serde::Deserialize;
    use serde_json::json;

    #[derive(Deserialize)]
    struct Metadata {
        option: Option<String>,
        required: bool,
    }

    #[derive(Deserialize)]
    struct Rule {
        code: String,
        activation: Option<Metadata>,
    }

    const UNNAMED: Named = Named {
        root: false,
        scoped: false,
    };

    #[test]
    fn every_catalog_activation_has_its_condition() {
        let catalog: Vec<Rule> = serde_json::from_str(CATALOG).expect("the catalog loads");

        let mismatched: Vec<&str> = catalog
            .iter()
            .filter(|rule| {
                let known = Activation::of(&rule.code)
                    .map(|activation| (activation.option(), activation.required));
                let listed = rule
                    .activation
                    .as_ref()
                    .map(|metadata| (metadata.option.as_deref(), metadata.required));
                known != listed
            })
            .map(|rule| rule.code.as_str())
            .collect();

        assert!(mismatched.is_empty(), "{mismatched:?}");
    }

    #[test]
    fn an_optional_policy_of_an_override_enables_its_rule_there() {
        let config = json!({"__structure__": {"contracts": {
            "api": {"navigation": {}},
            "core": {},
        }}});

        let found = declared(&config);

        let [navigation] = found.as_slice() else {
            panic!("one declared policy");
        };
        assert_eq!(navigation.code, "complexity/excess-attribute-depth");
        assert!(matches!(
            navigation.enables(&UNNAMED),
            Some(Scope::Overrides(names)) if names == &["api"]
        ));
    }

    #[test]
    fn a_required_policy_of_an_override_enables_its_rule_at_the_root() {
        let config = json!({"__structure__": {"contracts": {"api": {"imports": {}}}}});

        let found = declared(&config);

        assert!(matches!(found[0].enables(&UNNAMED), Some(Scope::Root)));
    }

    #[test]
    fn only_cycle_scopes_that_a_file_names_enable_the_cycle_check() {
        let enabled = |graph| {
            let config = json!({"architecture": {"import_graph": graph}});
            declared(&config)
                .iter()
                .any(|policy| policy.code == "architecture/import-cycle")
        };

        assert!(enabled(
            json!({"cycles": ["modules"], "__set__": ["cycles"]})
        ));
        assert!(!enabled(json!({"cycles": [], "__set__": ["cycles"]})));
        assert!(!enabled(
            json!({"cycles": ["siblings"], "__set__": ["type_checking"]})
        ));
    }

    #[test]
    fn an_entry_that_decides_the_rule_leaves_nothing_to_enable() {
        let root = json!({"__structure__": {"navigation": {}}});
        let scoped = json!({"__structure__": {"contracts": {"api": {"navigation": {}}}}});
        let exception = Named {
            root: false,
            scoped: true,
        };

        assert!(
            declared(&root)[0]
                .enables(&Named {
                    root: true,
                    scoped: false
                })
                .is_none()
        );
        // A package exception leaves the root's policy in effect elsewhere.
        assert!(declared(&root)[0].enables(&exception).is_some());
        assert!(declared(&scoped)[0].enables(&exception).is_none());
    }
}
