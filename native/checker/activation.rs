//! Which policy enables each rule, as `smelt.rules.activation.POLICIES`.
//!
//! The generated catalog carries each activation's option and whether its
//! policy is required; a test keeps this table in step with it.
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

fn max_patches_per_test(config: &Value) -> bool {
    let rules = &config["rules"];
    ["TST005", "tests/excess-patches"].iter().any(|key| {
        rules[*key].is_object() && rules[*key].get("max").is_some_and(|max| !max.is_null())
    })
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

static POLICIES: [(&str, Activation); 40] = [
    (
        "LAY007",
        config(|config| {
            let naming = &config["__structure__"]["file_naming"];
            is_set(&naming["yaml_extension"]) || is_set(&naming["compose_basename"])
        }),
    ),
    (
        "LAY013",
        config(|config| {
            config["project"]["workspace"] == "uv" && is_set(&config["project"]["workspace_layout"])
        }),
    ),
    (
        "ARC015",
        config(|config| truthy(&config["architecture"]["importers"])),
    ),
    (
        "ARC016",
        config(|config| contracts(config).any(|(_, contract)| truthy(&contract["symbols"]))),
    ),
    (
        "ARC017",
        config(|config| truthy(&config["architecture"]["optional_imports"])),
    ),
    (
        "ARC001",
        config(|config| truthy(&config["architecture"]["layers"])),
    ),
    (
        "ARC002",
        config(|config| is_set(&config["architecture"]["features"])),
    ),
    (
        "ARC003",
        config(|config| {
            layers(config).any(|layer| {
                layer["third_party"]["default"] == "deny" || truthy(&layer["third_party"]["deny"])
            })
        }),
    ),
    (
        "ARC005",
        config(|config| {
            truthy(&config["architecture"]["shared"])
                || layers(config).any(|layer| truthy(&layer["modules"]))
        }),
    ),
    (
        "ARC006",
        config(|config| {
            truthy(&config["architecture"]["composition_root"])
                || truthy(&config["architecture"]["wiring"])
        }),
    ),
    (
        "ARC007",
        config(|config| contracts(config).any(|(_, contract)| is_set(&contract["public"]))),
    ),
    (
        "IMP001",
        config(|config| {
            contracts(config).any(|(_, contract)| is_set(&contract["min_imports_to_bundle"]))
        }),
    ),
    (
        "ARC008",
        config(|config| {
            contracts(config).any(|(_, contract)| is_set(&contract["min_importers_to_export"]))
        }),
    ),
    ("IMP002", optional("module_import_exemptions", is_set)),
    ("TYP009", optional("anonymous_dict_min_keys", is_set)),
    (
        "ARC009",
        config(|config| truthy(&config["architecture"]["members"])),
    ),
    (
        "ARC010",
        config(|config| config["project"]["workspace"] == "uv"),
    ),
    (
        "LAY001",
        config(|config| truthy(&config["__structure__"]["forbidden_names"])),
    ),
    ("MOD002", optional("forbidden_class_affixes", is_set)),
    (
        "ARC014",
        config(|config| {
            contracts(config)
                .any(|(_, contract)| truthy(&contract["required"]) || truthy(&contract["public"]))
        }),
    ),
    ("IMP003", option("imports", is_set)),
    (
        "LAY002",
        option("module_docstrings", |value| {
            value == "forbid" || value == "require"
        }),
    ),
    (
        "TYP001",
        option("future_annotations", |value| {
            value == "forbid" || value == "when-needed"
        }),
    ),
    (
        "TYP002",
        option("future_annotations", |value| value == "when-needed"),
    ),
    (
        "LAY003",
        option("private_modules", |value| value == "forbid"),
    ),
    (
        "IDM002",
        option("type_dispatch", |value| {
            !value.is_null() && value["style"] == "match"
        }),
    ),
    ("VIS004", optional("public_attribute_boundary", is_set)),
    ("VIS005", optional("private_attribute_boundary", is_set)),
    ("CPX001", optional("navigation", is_set)),
    ("CPX002", optional("call_argument_kinds", is_set)),
    ("MOD004", optional("str_enum_values", is_set)),
    ("MOD006", option("dataclass_options", is_set)),
    ("IMP004", optional("third_party_reexports", truthy)),
    ("MOD007", option("bases", is_set)),
    ("MOD008", option("errors", is_set)),
    (
        "VIS008",
        optional("reexports", |value| value == "all" || value == "alias"),
    ),
    (
        "TST001",
        config(|config| config["tests"]["layout"] == "mirror"),
    ),
    (
        "TST003",
        config(|config| truthy(&config["tests"]["forbidden_mock_paths"])),
    ),
    ("TST005", config(max_patches_per_test)),
    (
        "TST018",
        Activation {
            required: false,
            condition: Condition::Config(|config| is_set(&config["tests"]["repeated_cleanup"])),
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
        assert_eq!(navigation.code, "CPX001");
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
