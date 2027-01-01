//! Rule activation with the precedence of `RuleSettings`.
use super::activation::{Activation, Named, Scope, lacks_policy};
use super::config::{Request, RuleMap};
use super::contracts::Contracts;
use super::patterns::is_within;
use super::rules::PORTED;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap, HashSet};

const ALL_RULES: &str = "ALL";
const STRICT_COVERAGE: &str = "architecture/uncovered-source";
/// They judge the declarations of project rules, which belong to either domain.
const PROJECT_RULE_AUDITS: [&str; 4] = [
    "meta/empty-project-rule-scope",
    "meta/empty-project-rule-target",
    "meta/unknown-project-rule-package",
    "meta/unused-project-rule-exclusion",
];

#[derive(Clone, Copy, PartialEq, Eq, Debug, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum RuleDomain {
    Style,
    Architecture,
}

#[derive(Deserialize)]
pub struct CatalogRule {
    pub domain: RuleDomain,
    pub code: String,
    pub name: String,
    #[serde(default)]
    pub summary: String,
    pub category: String,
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

impl CatalogRule {
    pub fn checked_in(&self, domain: Option<RuleDomain>) -> bool {
        domain.is_none_or(|domain| {
            domain == self.domain || PROJECT_RULE_AUDITS.contains(&self.code.as_str())
        })
    }

    /// Whether the run has every finding of the rule. An audit also judges the
    /// project rules of the other domain, so one domain cannot call an ignore unused.
    pub fn completed_in(&self, domain: Option<RuleDomain>) -> bool {
        domain.is_none_or(|domain| {
            domain == self.domain && !PROJECT_RULE_AUDITS.contains(&self.code.as_str())
        })
    }
}

struct Setting<'a> {
    enabled: bool,
    /// The config key that set it, such as `rules.api/forbidden-module-import`.
    location: String,
    /// The file of its rule layer; `None` outside the root rules.
    source: Option<&'a str>,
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
            // The first root entry of a rule enables it, also when only parameters are set.
            let parameters = layer.iter().filter(|(_, entry)| entry.value().is_none());
            for rule in parameters.filter_map(|(key, _)| rule_named(catalog, key)) {
                let code = rule.code.as_str();
                if !layers.iter().any(|earlier| earlier.contains_key(code)) {
                    let setting = Setting {
                        enabled: true,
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
            .filter(|rule| self.global_value(rule) == Some(true))
            .map(|rule| rule.code.as_str())
            .filter(|code| {
                !own.iter()
                    .any(|layer| layer.get(code).is_some_and(|setting| setting.enabled))
            })
            .collect();
        for layer in &mut self.layers {
            layer.retain(|code, _| !dormant.contains(code));
        }
    }

    /// A declared policy enables its rule wherever no entry decides it.
    fn enable_declared_policies(&mut self, request: &'a Request) {
        for policy in &request.declared_policies {
            let decided = |entries: &Entries| entries.contains_key(policy.code);
            let named = Named {
                root: self.layers.iter().any(decided),
                scoped: self
                    .packages
                    .values()
                    .chain(self.members.iter().map(|(_, entries)| entries))
                    .any(decided),
            };
            if !self.catalog.iter().any(|rule| rule.code == policy.code) {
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
                            enabled: true,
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

    fn default_enabled(&self, rule: &CatalogRule) -> bool {
        rule.enabled_by_default || self.implied.contains(rule.code.as_str())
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

    /// The last applicable setting wins. An explicit package decision beats the
    /// implied one at the same scope, then the member and root supply defaults.
    fn target_setting(
        &self,
        code: &str,
        contracts: &Contracts<'_>,
        module: &str,
        path: &str,
    ) -> Option<&Setting<'a>> {
        if !module.is_empty()
            && let Some((_, setting)) = contracts
                .resolved
                .iter()
                .filter(|contract| is_within(module, contract.package))
                .filter_map(|contract| {
                    let setting = self
                        .packages
                        .get(contract.name)
                        .and_then(|entries| entries.get(code))
                        .or_else(|| self.implied_packages.get(contract.name)?.get(code))?;
                    Some((contract.priority(), setting))
                })
                .max_by_key(|(priority, _)| *priority)
        {
            return Some(setting);
        }
        self.member_for(path)
            .and_then(|entries| entries.get(code))
            .or_else(|| self.layers.iter().rev().find_map(|layer| layer.get(code)))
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
                    .is_some_and(|setting| setting.enabled)
            });
        if setting == Some(false) && !package_enabled {
            return false;
        }
        let enabled = setting == Some(true) || selected || package_enabled;
        enabled && (select.is_empty() || selected)
    }

    fn global_value(&self, rule: &CatalogRule) -> Option<bool> {
        self.layers
            .iter()
            .rev()
            .find_map(|layer| layer.get(rule.code.as_str()).map(|setting| setting.enabled))
            .or_else(|| self.default_enabled(rule).then_some(true))
    }

    /// Whether a named setting anywhere can enable the rule.
    pub fn has_explicit_activation(&self, code: &str) -> bool {
        self.layers
            .iter()
            .chain(self.packages.values())
            .chain(self.members.iter().map(|(_, entries)| entries))
            .any(|entries| entries.get(code).is_some_and(|setting| setting.enabled))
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
        let setting = self.target_setting(code, contracts, module, path)?;
        setting
            .enabled
            .then_some((setting.location.as_str(), setting.source))
    }

    pub fn enabled(
        &self,
        rule: &CatalogRule,
        contracts: &Contracts<'_>,
        module: &str,
        path: &str,
        selected: bool,
    ) -> bool {
        self.target_setting(&rule.code, contracts, module, path)
            .map_or_else(
                || selected || self.default_enabled(rule),
                |setting| setting.enabled,
            )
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
    let mut broad: Vec<(u8, &str, Vec<&'a str>)> = raw
        .iter()
        .filter_map(|(key, setting)| {
            if setting.value() != Some("off") {
                return None;
            }
            let (level, codes) = broad_selection(catalog, key)?;
            Some((level, key.as_str(), codes))
        })
        .collect();
    broad.sort_by_key(|item| (item.0, item.1));
    for (_, key, codes) in broad {
        for code in codes {
            if !excluded.contains(code) {
                result.insert(
                    code,
                    Setting {
                        enabled: false,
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
            result.insert(
                rule.code.as_str(),
                Setting {
                    enabled: value == "on",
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
        .filter(|rule| {
            rule.category == wanted
                || rule
                    .code
                    .split_once('/')
                    .is_some_and(|(family, _)| family == wanted)
        })
        .map(|rule| rule.code.as_str())
        .collect();
    (!codes.is_empty()).then_some(codes)
}
