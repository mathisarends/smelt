//! Rule activation and severity with the precedence of `RuleSettings`.
use super::activation::{Activation, Named, Scope, lacks_policy};
use super::config::{Request, RuleMap};
use super::contracts::Contracts;
use super::patterns::is_within;
use super::rules::PORTED;
use serde::Deserialize;
use std::collections::{BTreeSet, HashMap, HashSet};

const ALL_RULES: &str = "ALL";
const STRICT_COVERAGE: &str = "architecture/uncovered-source";

#[derive(Deserialize)]
pub struct CatalogRule {
    pub code: String,
    pub name: String,
    #[serde(default)]
    pub summary: String,
    pub category: String,
    pub default_severity: String,
    pub enabled_by_default: bool,
    pub scope: String,
    /// The analysis indexes the rule reads, such as `syntax` or `imports`.
    #[serde(default)]
    pub requires: Vec<String>,
    /// What the rule asks for, as one instruction for the author of a file.
    #[serde(default)]
    pub instruction: String,
    /// Whether the instruction is worth reading before any edit.
    #[serde(default)]
    pub before_edit: bool,
}

struct Setting<'a> {
    value: &'a str,
    broad: bool,
    /// The config key that set it, such as `rules.api/forbidden-module-import`.
    location: String,
    /// The file of its rule layer; `None` outside the root rules.
    source: Option<&'a str>,
}

impl<'a> Setting<'a> {
    fn enables(&self) -> bool {
        !self.broad && self.value != "off"
    }

    /// Whether the entry decides its rule: an individual entry or a broad `off`.
    fn decides(&self) -> bool {
        !self.broad || self.value == "off"
    }

    fn apply(&self, inherited: Option<&'a str>) -> Option<&'a str> {
        if !self.broad || self.value == "off" {
            return Some(self.value);
        }
        let current = inherited?;
        Some(if rank(self.value) < rank(current) {
            self.value
        } else {
            current
        })
    }
}

fn rank(value: &str) -> u8 {
    match value {
        "hint" => 1,
        "warning" => 2,
        "error" => 3,
        _ => 0,
    }
}

type Entries<'a> = HashMap<&'a str, Setting<'a>>;

pub struct Settings<'a> {
    catalog: &'a [CatalogRule],
    layers: Vec<Entries<'a>>,
    packages: HashMap<&'a str, Entries<'a>>,
    /// Workspace members with their own rules, the most specific path first.
    members: Vec<(&'a str, Entries<'a>)>,
    /// The rules a declared policy enables at the level of the root rules.
    implied: HashSet<&'a str>,
    /// The rules the policy of a style override enables in its contract.
    implied_packages: HashMap<&'a str, Entries<'a>>,
    /// Strict coverage runs its guard whatever the selection.
    strict_coverage: bool,
}

impl<'a> Settings<'a> {
    pub fn new(catalog: &'a [CatalogRule], request: &'a Request) -> Self {
        let mut guard = HashSet::new();
        if request.strict_coverage {
            guard.insert(STRICT_COVERAGE);
        }
        let project_rules: HashSet<&str> = catalog
            .iter()
            .filter(|rule| rule.scope != "source")
            .map(|rule| rule.code.as_str())
            .collect();
        let mut layers: Vec<Entries> = Vec::with_capacity(request.rule_layers.len());
        for (index, layer) in request.rule_layers.iter().enumerate() {
            let source = request.rule_sources.get(index).map(String::as_str);
            let mut settings = entries(catalog, layer, &guard, "rules", source);
            // The first root entry of a rule enables it, also without a severity.
            let parameters = layer.iter().filter(|(_, entry)| entry.value().is_none());
            for rule in parameters.filter_map(|(key, _)| rule_named(catalog, key)) {
                let code = rule.code.as_str();
                if !layers.iter().any(|earlier| earlier.contains_key(code)) {
                    let setting = Setting {
                        value: rule.default_severity.as_str(),
                        broad: false,
                        location: format!("rules.{code}"),
                        source,
                    };
                    settings.insert(code, setting);
                }
            }
            layers.push(settings);
        }
        let packages = request
            .contracts
            .iter()
            .map(|(name, contract)| {
                let location = match &contract.style_location {
                    Some(location) => format!("{location}.rules"),
                    None => format!("overrides.{name}.rules"),
                };
                (
                    name.as_str(),
                    entries(catalog, &contract.rules, &project_rules, &location, None),
                )
            })
            .collect();
        let mut members: Vec<(&str, Entries)> = request
            .member_rules
            .iter()
            .map(|(path, rules)| {
                let location = format!("members.{path}.rules");
                (
                    path.as_str(),
                    entries(catalog, rules, &guard, &location, None),
                )
            })
            .collect();
        members.sort_by_key(|(path, _)| std::cmp::Reverse(path.len()));
        let mut settings = Self {
            catalog,
            layers,
            packages,
            members,
            implied: HashSet::new(),
            implied_packages: HashMap::new(),
            strict_coverage: request.strict_coverage,
        };
        settings.enable_declared_policies(request);
        settings.suspend_dormant_rules(request);
        settings
    }

    /// `_suspend_dormant_rules`: a rule that only bases enable waits for its policy.
    fn suspend_dormant_rules(&mut self, request: &Request) {
        let own = self.layers.get(request.inherited_layers..).unwrap_or(&[]);
        let dormant: Vec<&str> = self
            .catalog
            .iter()
            .filter(|rule| lacks_policy(&rule.code, &request.declared_policies))
            .filter(|rule| self.global_value(rule).is_some_and(|value| value != "off"))
            .map(|rule| rule.code.as_str())
            .filter(|code| {
                !own.iter()
                    .any(|layer| layer.get(code).is_some_and(Setting::enables))
            })
            .collect();
        for layer in &mut self.layers {
            layer.retain(|code, _| !dormant.contains(code));
        }
    }

    /// A declared policy enables its rule wherever no entry decides it.
    fn enable_declared_policies(&mut self, request: &'a Request) {
        for policy in &request.declared_policies {
            let decided =
                |entries: &Entries| entries.get(policy.code).is_some_and(Setting::decides);
            let named = Named {
                root: self.layers.iter().any(decided),
                scoped: self
                    .packages
                    .values()
                    .chain(self.members.iter().map(|(_, entries)| entries))
                    .any(decided),
            };
            let Some(rule) = self.catalog.iter().find(|rule| rule.code == policy.code) else {
                continue;
            };
            match policy.enables(&named) {
                None => {}
                Some(Scope::Root) => {
                    self.implied.insert(policy.code);
                }
                Some(Scope::Overrides(names)) => {
                    let option = Activation::of(policy.code).and_then(Activation::option);
                    for name in names {
                        let style = request
                            .contracts
                            .get(name)
                            .and_then(|contract| contract.style_location.clone())
                            .unwrap_or_else(|| format!("overrides.{name}"));
                        let setting = Setting {
                            value: rule.default_severity.as_str(),
                            broad: false,
                            location: format!("{style}.{}", option.unwrap_or_default()),
                            source: None,
                        };
                        self.implied_packages
                            .entry(name.as_str())
                            .or_default()
                            .insert(policy.code, setting);
                    }
                }
            }
        }
    }

    fn default_value(&self, rule: &'a CatalogRule) -> Option<&'a str> {
        (rule.enabled_by_default || self.implied.contains(rule.code.as_str()))
            .then_some(rule.default_severity.as_str())
    }

    /// The innermost workspace member with a config that contains `path`.
    fn member_for(&self, path: &str) -> Option<&Entries<'a>> {
        self.members
            .iter()
            .find(|(member, _)| {
                path == *member
                    || path
                        .strip_prefix(member)
                        .is_some_and(|rest| rest.starts_with('/'))
            })
            .map(|(_, entries)| entries)
    }

    /// The root layers, the member owning `path`, then the contracts around `module`.
    fn target_settings(
        &self,
        code: &str,
        contracts: &Contracts<'_>,
        module: &str,
        path: &str,
    ) -> Vec<&Setting<'a>> {
        let mut settings: Vec<&Setting<'a>> = self
            .layers
            .iter()
            .filter_map(|layer| layer.get(code))
            .collect();
        settings.extend(self.member_for(path).and_then(|entries| entries.get(code)));
        if !module.is_empty() {
            let mut candidates: Vec<_> = contracts
                .resolved
                .iter()
                .filter(|contract| is_within(module, contract.package))
                .collect();
            candidates.sort_by_key(|contract| contract.priority());
            // A cap in the override still applies to the rule its policy enables.
            settings.extend(candidates.into_iter().flat_map(|contract| {
                [&self.implied_packages, &self.packages]
                    .into_iter()
                    .filter_map(|packages| packages.get(contract.name)?.get(code))
            }));
        }
        settings
    }

    /// The ported rules this selection runs.
    pub fn active(&self, select: &[String]) -> Vec<&'a CatalogRule> {
        self.selected(select)
            .filter(|rule| rule.category == "project" || PORTED.contains(&rule.code.as_str()))
            .collect()
    }

    /// Every rule this selection runs, including those that judge the report afterwards.
    pub fn selected(&self, select: &[String]) -> impl Iterator<Item = &'a CatalogRule> {
        self.catalog
            .iter()
            .filter(move |rule| self.is_active(rule, select))
    }

    fn is_active(&self, rule: &'a CatalogRule, select: &[String]) -> bool {
        if self.strict_coverage && rule.code == STRICT_COVERAGE {
            return true;
        }
        let selected = select.iter().any(|prefix| {
            let wanted = prefix.trim().to_uppercase();
            wanted == ALL_RULES || rule.code == prefix.trim()
        });
        let setting = self.global_value(rule);
        let package_enabled = self
            .packages
            .values()
            .chain(self.implied_packages.values())
            .chain(self.members.iter().map(|(_, entries)| entries))
            .any(|settings| {
                settings
                    .get(rule.code.as_str())
                    .is_some_and(Setting::enables)
            });
        if setting == Some("off") && !package_enabled {
            return false;
        }
        let enabled = setting.is_some_and(|value| value != "off") || selected || package_enabled;
        enabled && (select.is_empty() || selected)
    }

    /// The severity an active rule runs with: its setting, else its default.
    pub fn active_severity(&self, rule: &'a CatalogRule) -> &'a str {
        self.global_value(rule)
            .filter(|value| *value != "off")
            .unwrap_or(rule.default_severity.as_str())
    }

    fn global_value(&self, rule: &'a CatalogRule) -> Option<&'a str> {
        let mut value = self.default_value(rule);
        for layer in &self.layers {
            if let Some(setting) = layer.get(rule.code.as_str()) {
                value = setting.apply(value);
            }
        }
        value
    }

    /// Whether a named setting anywhere can enable the rule.
    pub fn has_explicit_activation(&self, code: &str) -> bool {
        self.layers
            .iter()
            .chain(self.packages.values())
            .chain(self.members.iter().map(|(_, entries)| entries))
            .any(|entries| entries.get(code).is_some_and(Setting::enables))
    }

    /// Whether a named setting or a declared policy can enable the rule.
    pub fn has_activation(&self, code: &str) -> bool {
        self.has_explicit_activation(code)
            || self.implied.contains(code)
            || self
                .implied_packages
                .values()
                .any(|entries| entries.contains_key(code))
    }

    /// The location and file of the named setting enabling `code` in `module`,
    /// after precedence and disables.
    pub fn explicit_activation(
        &self,
        code: &str,
        contracts: &Contracts<'_>,
        module: &str,
        path: &str,
    ) -> Option<(&str, Option<&'a str>)> {
        for setting in self
            .target_settings(code, contracts, module, path)
            .into_iter()
            .rev()
        {
            if setting.value == "off" {
                return None;
            }
            if setting.enables() {
                return Some((setting.location.as_str(), setting.source));
            }
        }
        None
    }

    /// The severity of a finding at `path` in `module`; `None` when the rule is off there.
    pub fn severity(
        &self,
        rule: &'a CatalogRule,
        contracts: &Contracts<'_>,
        module: &str,
        path: &str,
        selected: bool,
    ) -> Option<&'a str> {
        let mut value = self.default_value(rule);
        for setting in self.target_settings(&rule.code, contracts, module, path) {
            value = setting.apply(value);
        }
        if value.is_none() && selected {
            value = Some(rule.default_severity.as_str());
        }
        value.filter(|severity| *severity != "off")
    }

    /// Resolve a name, family, code prefix or ALL against the catalog.
    pub fn matching_codes(&self, selector: &str) -> BTreeSet<String> {
        let wanted = selector.trim();
        if let Some(codes) = family_codes(self.catalog, wanted) {
            return codes.into_iter().map(str::to_owned).collect();
        }
        let lowered = wanted.to_lowercase();
        if let Some(rule) = self
            .catalog
            .iter()
            .find(|rule| lowered.to_uppercase() == rule.code || lowered == rule.name)
        {
            return BTreeSet::from([rule.code.clone()]);
        }
        let prefix = wanted.to_uppercase();
        self.catalog
            .iter()
            .filter(|_| prefix == ALL_RULES)
            .map(|rule| rule.code.clone())
            .collect()
    }
}

fn rule_named<'a>(catalog: &'a [CatalogRule], key: &str) -> Option<&'a CatalogRule> {
    catalog
        .iter()
        .find(|rule| rule.code == key || rule.name == key)
}

/// Resolve selectors to settings: ALL, then families, then individual rules.
fn entries<'a>(
    catalog: &'a [CatalogRule],
    raw: &'a RuleMap,
    excluded: &HashSet<&str>,
    location: &str,
    source: Option<&'a str>,
) -> Entries<'a> {
    let mut result = Entries::new();
    let mut broad: Vec<(u8, &str, Vec<&'a str>, &'a str)> = raw
        .iter()
        .filter_map(|(key, setting)| {
            let value = setting.value()?;
            let (level, codes) = broad_selection(catalog, key)?;
            Some((level, key.as_str(), codes, value))
        })
        .collect();
    broad.sort_by_key(|item| (item.0, item.1));
    for (_, key, codes, value) in broad {
        for code in codes {
            if !excluded.contains(code) {
                result.insert(
                    code,
                    Setting {
                        value,
                        broad: true,
                        location: format!("{location}.{key}"),
                        source,
                    },
                );
            }
        }
    }
    for (key, setting) in raw {
        let Some(value) = setting.value() else {
            continue;
        };
        if broad_selection(catalog, key).is_some() {
            continue;
        }
        if let Some(rule) = rule_named(catalog, key) {
            let value = if value == "on" {
                rule.default_severity.as_str()
            } else {
                value
            };
            result.insert(
                rule.code.as_str(),
                Setting {
                    value,
                    broad: false,
                    location: format!("{location}.{key}"),
                    source,
                },
            );
        }
    }
    result
}

fn broad_selection<'a>(catalog: &'a [CatalogRule], key: &str) -> Option<(u8, Vec<&'a str>)> {
    if key == ALL_RULES {
        return Some((0, catalog.iter().map(|rule| rule.code.as_str()).collect()));
    }
    family_codes(catalog, key).map(|codes| (1, codes))
}

fn family_codes<'a>(catalog: &'a [CatalogRule], selector: &str) -> Option<Vec<&'a str>> {
    let lowered = selector.trim().to_lowercase();
    let wanted = lowered.strip_suffix('/').unwrap_or(&lowered);
    let codes: Vec<&str> = catalog
        .iter()
        .filter(|rule| rule.category == wanted)
        .map(|rule| rule.code.as_str())
        .collect();
    (!codes.is_empty()).then_some(codes)
}
