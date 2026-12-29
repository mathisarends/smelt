//! Rule activation as `smelt.engine.rules.settings.RuleSettings`
//! resolves them, for the root, workspace members and package contracts.
//!
//! Every configuration the Python settings would reject returns `Err(())`, so
//! the Python CLI reports it instead.
use super::validate::Inventory;
pub(crate) use crate::checker::CatalogRule as Rule;
use crate::checker::activation::{Activation, Declared, Named, Scope, declared, lacks_policy};
use crate::checker::config::{models::TEST_PARAMETERS, override_priority};
use crate::checker::patterns::ModulePattern;
use serde_json::Value;
use std::collections::{BTreeSet, HashMap, HashSet};

pub const STRICT_COVERAGE: &str = "architecture/uncovered-source";
const ALL_RULES: &str = "ALL";
const CATEGORIES: [&str; 13] = [
    "architecture",
    "api",
    "layout",
    "visibility",
    "modeling",
    "typing",
    "complexity",
    "idioms",
    "pydantic",
    "tests",
    "docs",
    "project",
    "meta",
];
/// The limit option and the rule code of each rule that takes a `max`.
const LIMIT_RULES: [(&str, &str, &str); 14] = [
    (
        "max_boolean_terms",
        "complexity/excess-boolean-terms",
        "complexity/excess-boolean-terms",
    ),
    (
        "max_boolean_nesting",
        "complexity/excess-boolean-nesting",
        "complexity/excess-boolean-nesting",
    ),
    (
        "max_branch_statements",
        "complexity/excess-branch-statements",
        "complexity/excess-branch-statements",
    ),
    (
        "max_module_imports",
        "complexity/excess-module-imports",
        "complexity/excess-module-imports",
    ),
    (
        "max_module_name_parts",
        "layout/excess-module-name-parts",
        "layout/excess-module-name-parts",
    ),
    (
        "max_positional_parameters",
        "complexity/excess-positional-parameters",
        "complexity/excess-positional-parameters",
    ),
    (
        "max_comprehension_loops",
        "complexity/excess-comprehension-steps",
        "complexity/excess-comprehension-steps",
    ),
    (
        "max_constructor_decisions",
        "complexity/excess-constructor-decisions",
        "complexity/excess-constructor-decisions",
    ),
    (
        "max_constructor_parameters",
        "complexity/excess-constructor-parameters",
        "complexity/excess-constructor-parameters",
    ),
    (
        "max_private_definitions",
        "complexity/excess-private-definitions",
        "complexity/excess-private-definitions",
    ),
    (
        "max_patches_per_test",
        "tests/excess-patches",
        "tests/excess-patches",
    ),
    (
        "max_uncovered_facade_callers",
        "meta/uncovered-package-facade",
        "meta/uncovered-package-facade",
    ),
    (
        "max_paragraph_words",
        "docs/excess-paragraph-words",
        "docs/excess-paragraph-words",
    ),
    (
        "max_instruction_words",
        "docs/excess-instruction-words",
        "docs/excess-instruction-words",
    ),
];
/// Project-wide limits that package and member entries cannot refine.
const ROOT_LIMITS: [&str; 4] = [
    "tests/excess-patches",
    "meta/uncovered-package-facade",
    "docs/excess-instruction-words",
    "docs/excess-paragraph-words",
];

pub struct Catalog {
    pub rules: Vec<Rule>,
    /// Each code and rule name to its code.
    codes: HashMap<String, String>,
}

impl Catalog {
    pub fn new(rules: Vec<Rule>) -> Self {
        let mut codes = HashMap::new();
        for rule in &rules {
            codes.insert(rule.code.clone(), rule.code.clone());
        }
        for rule in &rules {
            codes.insert(rule.name.clone(), rule.code.clone());
        }
        Self { rules, codes }
    }

    pub fn by_code(&self, code: &str) -> Option<&Rule> {
        self.rules.iter().find(|rule| rule.code == code)
    }

    /// `RuleSet.family_codes`: the codes of `modeling` or `modeling/`.
    pub fn family_codes(&self, selector: &str) -> Option<Vec<&str>> {
        let lowered = selector.trim().to_lowercase();
        let wanted = lowered.strip_suffix('/').unwrap_or(&lowered);
        if !CATEGORIES.contains(&wanted)
            && !self.rules.iter().any(|rule| {
                rule.code
                    .split_once('/')
                    .is_some_and(|(family, _)| family == wanted)
            })
        {
            return None;
        }
        Some(
            self.rules
                .iter()
                .filter(|rule| {
                    rule.category == wanted
                        || rule
                            .code
                            .split_once('/')
                            .is_some_and(|(family, _)| family == wanted)
                })
                .map(|rule| rule.code.as_str())
                .collect(),
        )
    }

    /// `RuleSet.matching_codes`: a name, family, code prefix or ALL.
    pub fn matching_codes(&self, selector: &str) -> Vec<&str> {
        let wanted = selector.trim();
        if let Some(family) = self.family_codes(wanted) {
            return family;
        }
        let lowered = wanted.to_lowercase();
        let lookup = lowered.trim();
        if let Some(rule) = self
            .rules
            .iter()
            .find(|rule| lookup.to_uppercase() == rule.code || lookup == rule.name)
        {
            return vec![rule.code.as_str()];
        }
        let prefix = wanted.to_uppercase();
        self.rules
            .iter()
            .filter(|_| prefix == ALL_RULES)
            .map(|rule| rule.code.as_str())
            .collect()
    }

    /// `ALL` or a family, with its breadth rank.
    fn broad_selection(&self, key: &str) -> Option<(u8, Vec<&str>)> {
        if key == ALL_RULES {
            return Some((
                0,
                self.rules.iter().map(|rule| rule.code.as_str()).collect(),
            ));
        }
        self.family_codes(key).map(|codes| (1, codes))
    }

    fn code_of(&self, key: &str) -> Option<&str> {
        self.codes.get(key).map(String::as_str)
    }
}

/// The state an entry sets; `None` when it only sets the rule's max.
fn raw_value(setting: &Value) -> Option<&str> {
    match setting {
        Value::String(value) => Some(value),
        Value::Object(entry) => entry.get("state").and_then(Value::as_str),
        _ => None,
    }
}

fn entry_max(setting: &Value) -> Option<&Value> {
    setting.get("max").filter(|value| !value.is_null())
}

#[derive(Clone)]
struct Setting {
    enabled: bool,
    /// Whether the entry states a reason.
    reason: bool,
}

type Entries = HashMap<String, Setting>;

/// A resolved contract: its name and the package it matched.
pub struct Resolved {
    pub name: String,
    pub package: String,
}

/// The settings that apply to one file or module: its workspace member's and
/// its package contracts', the least specific contract first.
#[derive(Clone, PartialEq, Eq, Hash)]
struct Target {
    member: Option<usize>,
    packages: Vec<usize>,
}

pub struct Policy<'a> {
    catalog: &'a Catalog,
    config: &'a Value,
    raw_layers: &'a [Value],
    layers: Vec<Entries>,
    /// The rules of each package contract, in contract order.
    packages: Vec<(String, Entries)>,
    /// The rules of each workspace member config, in config order.
    members: Vec<(String, Entries)>,
    /// The indexes of `members`, the longest path first.
    member_order: Vec<usize>,
    /// The rules whose policy the root or a member architecture declares.
    declared: Vec<Declared>,
    /// The rules a declared policy enables at the level of the root rules.
    implied: HashSet<&'static str>,
    /// The rules the policy of a style override enables, parallel to `packages`.
    implied_packages: Vec<HashSet<&'static str>>,
    strict: bool,
}

impl<'a> Policy<'a> {
    /// The settings of `config`, whose first `inherited` rule layers come from bases.
    pub fn new(
        catalog: &'a Catalog,
        config: &'a Value,
        layers: &'a [Value],
        inherited: usize,
    ) -> Result<Self, ()> {
        let policy = Self::build(catalog, config, layers, Some(inherited))?;
        policy.member_override_issues(None)?;
        Ok(policy)
    }

    /// `RuleSettings(...)`, or without `inherited` the unvalidated settings of a
    /// workspace root, which keep the state of a dormant rule.
    fn build(
        catalog: &'a Catalog,
        config: &'a Value,
        layers: &'a [Value],
        inherited: Option<usize>,
    ) -> Result<Self, ()> {
        let strict = strict_coverage(layers);
        let guard = guard(strict);
        let project_rules: HashSet<&str> = catalog
            .rules
            .iter()
            .filter(|rule| rule.scope != "source")
            .map(|rule| rule.code.as_str())
            .collect();
        let mut issues = 0usize;
        let mut resolved_layers = Vec::new();
        for layer in layers {
            let mut entries = entries(catalog, layer, &guard, &mut issues);
            for (key, value) in layer.as_object().into_iter().flatten() {
                if value.is_object() && raw_value(value).is_none() {
                    if catalog.by_code(key).is_none() {
                        issues += 1;
                        continue;
                    };
                    if !resolved_layers
                        .iter()
                        .any(|layer: &Entries| layer.contains_key(key))
                    {
                        entries.insert(
                            key.clone(),
                            Setting {
                                enabled: true,
                                reason: has_reason(value),
                            },
                        );
                    }
                }
            }
            resolved_layers.push(entries);
        }
        let contracts = config["__structure__"]["contracts"].as_object();
        let mut packages = Vec::new();
        for (name, contract) in contracts.into_iter().flatten() {
            packages.push((
                name.clone(),
                entries(catalog, &contract["rules"], &project_rules, &mut issues),
            ));
        }
        let mut members = Vec::new();
        for (path, member) in config["members"].as_object().into_iter().flatten() {
            members.push((
                path.clone(),
                entries(catalog, &member["rules"], &guard, &mut issues),
            ));
        }
        let mut member_order: Vec<usize> = (0..members.len()).collect();
        member_order.sort_by_key(|index| std::cmp::Reverse(members[*index].0.len()));
        let mut policy = Self {
            catalog,
            config,
            raw_layers: layers,
            layers: resolved_layers,
            implied_packages: vec![HashSet::new(); packages.len()],
            packages,
            members,
            member_order,
            declared: declared(config),
            implied: HashSet::new(),
            strict,
        };
        policy.enable_declared_policies();
        let refinements = config["overrides"]
            .as_object()
            .into_iter()
            .flatten()
            .map(|(_, override_)| &override_["rules"])
            .chain(
                config["members"]
                    .as_object()
                    .into_iter()
                    .flatten()
                    .map(|(_, member)| &member["rules"]),
            );
        for rules in refinements {
            for (key, value) in rules.as_object().into_iter().flatten() {
                if TEST_PARAMETERS
                    .iter()
                    .any(|&(_, _, field)| !value[field].is_null())
                {
                    issues += 1;
                }
                if catalog
                    .code_of(key)
                    .is_some_and(|code| ROOT_LIMITS.contains(&code))
                    && value.is_object()
                    && entry_max(value).is_some()
                {
                    issues += 1;
                }
            }
        }
        if let Some(inherited) = inherited {
            policy.suspend_dormant_rules(inherited);
        }
        for entry in config["ignore"].as_array().into_iter().flatten() {
            let rule = entry["rule"].as_str().unwrap_or_default();
            if catalog.matching_codes(rule).is_empty() {
                issues += 1;
            }
        }
        if issues > 0 || (inherited.is_some() && policy.policy_issues()) {
            return Err(());
        }
        // Only the root rules enable it.
        let member_guards = policy
            .members
            .iter()
            .filter_map(|(_, entries)| entries.get(STRICT_COVERAGE));
        for setting in member_guards {
            if strict != setting.enabled {
                return Err(());
            }
        }
        if policy.packages.iter().any(|(_, settings)| {
            settings
                .keys()
                .any(|code| project_rules.contains(code.as_str()))
        }) {
            return Err(());
        }
        Ok(policy)
    }

    /// `_declared_enablements`: a declared policy enables its rule wherever no
    /// entry decides it.
    fn enable_declared_policies(&mut self) {
        for policy in &self.declared {
            let decided = |entries: &Entries| entries.contains_key(policy.code);
            let named = Named {
                root: self.layers.iter().any(decided),
                scoped: self
                    .members
                    .iter()
                    .chain(&self.packages)
                    .any(|(_, entries)| decided(entries)),
            };
            match policy.enables(&named) {
                None => {}
                Some(Scope::Root) => {
                    self.implied.insert(policy.code);
                }
                Some(Scope::Overrides(names)) => {
                    for (index, (name, _)) in self.packages.iter().enumerate() {
                        if names.contains(name) {
                            self.implied_packages[index].insert(policy.code);
                        }
                    }
                }
            }
        }
    }

    /// `_suspend_dormant_rules`: a rule that only bases enable waits for its policy.
    fn suspend_dormant_rules(&mut self, inherited: usize) {
        let own = self.layers.get(inherited..).unwrap_or(&[]);
        let dormant: HashSet<&str> = self
            .catalog
            .rules
            .iter()
            .map(|rule| rule.code.as_str())
            .filter(|code| lacks_policy(code, &self.declared))
            .filter(|code| self.declared_value(code) == Some(true))
            .filter(|code| {
                !own.iter()
                    .any(|layer| layer.get(*code).is_some_and(|setting| setting.enabled))
            })
            .collect();
        for layer in &mut self.layers {
            layer.retain(|code, _| !dormant.contains(code.as_str()));
        }
    }

    fn declared_value(&self, code: &str) -> Option<bool> {
        self.layers
            .iter()
            .rev()
            .find_map(|layer| layer.get(code).map(|setting| setting.enabled))
    }

    fn global_value(&self, rule: &Rule) -> Option<bool> {
        self.declared_value(&rule.code).or_else(|| {
            (rule.enabled_by_default || self.implied.contains(rule.code.as_str())).then_some(true)
        })
    }

    /// Whether a package contract or workspace member enables the rule locally.
    pub fn has_package_activation(&self, code: &str) -> bool {
        self.packages
            .iter()
            .chain(&self.members)
            .any(|(_, settings)| settings.get(code).is_some_and(|setting| setting.enabled))
            || self
                .implied_packages
                .iter()
                .any(|codes| codes.contains(code))
    }

    fn policy_issues(&self) -> bool {
        self.catalog.rules.iter().any(|rule| {
            if !lacks_policy(&rule.code, &self.declared) {
                return false;
            }
            let enables =
                |layer: &Entries| layer.get(&rule.code).is_some_and(|setting| setting.enabled);
            // A later root layer can turn off a rule that an earlier base enabled.
            let root =
                self.declared_value(&rule.code) == Some(true) && self.layers.iter().any(enables);
            let scoped = self
                .members
                .iter()
                .map(|(_, entries)| entries)
                .chain(self.packages.iter().map(|(_, entries)| entries))
                .any(enables);
            root || scoped
        })
    }

    /// The codes `--select` or `--ignore` prefixes name; `Err` for an unknown one.
    pub fn selected_codes(&self, prefixes: &[String]) -> Result<Vec<&'a str>, ()> {
        let mut codes = Vec::new();
        for prefix in prefixes {
            let matches = self.catalog.matching_codes(prefix);
            if matches.is_empty() {
                return Err(());
            }
            codes.extend(matches);
        }
        Ok(codes)
    }

    /// Why an explicitly requested single rule could not run, even if a
    /// separate mandatory coverage check did run.
    pub fn skip_reason(&self, code: &str, active: &[&Rule]) -> Option<&'static str> {
        let rule = self.catalog.by_code(code)?;
        if !active.iter().any(|item| item.code == code) {
            return Some(if self.global_value(rule) == Some(false) {
                "disabled"
            } else {
                "ignored"
            });
        }
        lacks_policy(code, &self.declared).then_some("missing_policy")
    }

    /// `_resolve_active_rules`: each active rule.
    pub fn active(&self, select: &[&str], ignore: &[&str]) -> Result<Vec<&'a Rule>, ()> {
        let matches = |code: &str, prefixes: &[&str]| {
            prefixes.iter().any(|prefix| {
                let wanted = prefix.trim().to_uppercase();
                wanted == ALL_RULES || code == prefix.trim()
            })
        };
        let mut active = Vec::new();
        for rule in &self.catalog.rules {
            let setting = self.global_value(rule);
            if rule.code == STRICT_COVERAGE && self.strict {
                if setting == Some(false) || matches(&rule.code, ignore) {
                    return Err(());
                }
                active.push(rule);
                continue;
            }
            if !select.is_empty() && !matches(&rule.code, select) || matches(&rule.code, ignore) {
                continue;
            }
            if setting == Some(true)
                || (setting.is_none() && !select.is_empty())
                || self.has_package_activation(&rule.code)
            {
                active.push(rule);
            }
        }
        Ok(active)
    }

    /// `validate_packages`: `Err` where it would raise.
    pub fn validate_packages(
        &self,
        resolved: &[Resolved],
        inventory: &Inventory,
    ) -> Result<(), ()> {
        self.member_override_issues(Some((inventory, resolved)))
    }

    /// Disabling an inherited rule in a member requires a reason.
    fn member_override_issues(&self, ctx: Option<(&Inventory, &[Resolved])>) -> Result<(), ()> {
        let Some(base) = self.config.get("__workspace_base__") else {
            return Ok(());
        };
        let root = Policy::build(self.catalog, base, self.raw_layers, None)?;
        let guard = guard(self.strict);
        let base_contracts = base["__structure__"]["contracts"].as_object();
        let root_resolved: Vec<Resolved> = ctx
            .map(|(_, resolved)| resolved)
            .unwrap_or_default()
            .iter()
            .filter(|contract| {
                base_contracts.is_some_and(|names| names.contains_key(&contract.name))
            })
            .map(|contract| Resolved {
                name: contract.name.clone(),
                package: contract.package.clone(),
            })
            .collect();
        for (path, member) in self.config["members"].as_object().into_iter().flatten() {
            let mut maps: Vec<(&Value, Option<&str>)> = vec![(&member["rules"], None)];
            maps.extend(
                member["__structure__"]["contracts"]
                    .as_object()
                    .into_iter()
                    .flatten()
                    .map(|(_, contract)| (&contract["rules"], contract["match"].as_str())),
            );
            let prefix = format!("{path}/");
            for (raw, pattern) in maps {
                let mut ignored = 0;
                let settings = entries(self.catalog, raw, &guard, &mut ignored);
                let pattern = pattern
                    .map(ModulePattern::new)
                    .transpose()
                    .map_err(|_| ())?;
                let mut targets = HashSet::new();
                for (file, module) in ctx
                    .map(|(inventory, _)| &inventory.sources)
                    .into_iter()
                    .flatten()
                {
                    if !file.starts_with(&prefix) {
                        continue;
                    }
                    if let Some(pattern) = &pattern {
                        let segments: Vec<&str> = module.split('.').collect();
                        if !(1..=segments.len())
                            .any(|end| pattern.matches(&segments[..end].join(".")))
                        {
                            continue;
                        }
                    }
                    targets.insert(root.target(&root_resolved, Some(module), Some(file)));
                }
                for (code, setting) in &settings {
                    if guard.contains(code.as_str()) || setting.reason {
                        continue;
                    }
                    let Some(rule) = self.catalog.by_code(code) else {
                        continue;
                    };
                    let option = Activation::of(&rule.code).and_then(Activation::option);
                    let default =
                        if option.is_some_and(|option| base["__structure__"][option].is_null()) {
                            root.declared_value(code)
                        } else {
                            root.global_value(rule)
                        };
                    if !setting.enabled
                        && (default == Some(true)
                            || targets
                                .iter()
                                .any(|target| root.enabled_at(rule, target, false)))
                    {
                        return Err(());
                    }
                }
            }
        }
        Ok(())
    }

    /// `_member_for`: the innermost workspace member with a config that holds `location`.
    fn member_for(&self, location: &str) -> Option<usize> {
        self.member_order.iter().copied().find(|index| {
            let path = self.members[*index].0.as_str();
            location == path
                || location
                    .strip_prefix(path)
                    .is_some_and(|rest| rest.starts_with('/'))
        })
    }

    /// The member and package contracts whose settings apply in `module` at `location`.
    fn target(
        &self,
        resolved: &[Resolved],
        module: Option<&str>,
        location: Option<&str>,
    ) -> Target {
        let member = location.and_then(|location| self.member_for(location));
        let mut packages = Vec::new();
        if let Some(module) = module.filter(|module| !module.is_empty()) {
            let mut candidates: Vec<&Resolved> = resolved
                .iter()
                .filter(|contract| {
                    module == contract.package
                        || module
                            .strip_prefix(contract.package.as_str())
                            .is_some_and(|rest| rest.starts_with('.'))
                })
                .collect();
            candidates.sort_by_key(|contract| {
                let spec = &self.config["__structure__"]["contracts"][&contract.name];
                override_priority(
                    &contract.package,
                    spec["match"].as_str().unwrap_or_default(),
                    spec["__override_order__"].as_u64().unwrap_or_default(),
                )
            });
            packages.extend(candidates.iter().filter_map(|contract| {
                self.packages
                    .iter()
                    .position(|(name, _)| *name == contract.name)
            }));
        }
        Target { member, packages }
    }

    fn enabled_at(&self, rule: &Rule, target: &Target, selected: bool) -> bool {
        let mut enabled = self.global_value(rule).unwrap_or(selected);
        if let Some(setting) = target
            .member
            .and_then(|index| self.members[index].1.get(&rule.code))
        {
            enabled = setting.enabled;
        }
        for index in &target.packages {
            if self.implied_packages[*index].contains(rule.code.as_str()) {
                enabled = true;
            }
            if let Some(setting) = self.packages[*index].1.get(&rule.code) {
                enabled = setting.enabled;
            }
        }
        enabled
    }

    pub fn enabled_for_path(
        &self,
        rule: &Rule,
        resolved: &[Resolved],
        sources: &HashMap<String, String>,
        path: Option<&str>,
        selected: bool,
    ) -> Result<bool, ()> {
        let path = path.filter(|path| !path.is_empty());
        let module = match path {
            Some(path) => module_for(self.config, sources, path)?,
            None => None,
        };
        let target = self.target(resolved, module.as_deref(), path);
        Ok(self.enabled_at(rule, &target, selected))
    }
}

/// `_strict_guard`: the codes broad selectors leave alone.
fn guard(strict: bool) -> HashSet<&'static str> {
    if strict {
        HashSet::from([STRICT_COVERAGE])
    } else {
        HashSet::new()
    }
}

/// `enabled_for_path`'s module: the source at `path`, or the module a path
/// below a source root would be; `Err` where the Python engine would raise.
pub fn module_for(
    config: &Value,
    sources: &HashMap<String, String>,
    path: &str,
) -> Result<Option<String>, ()> {
    if let Some(module) = sources.get(path) {
        return Ok(Some(module.clone()));
    }
    let project = &config["project"];
    let roots: Vec<&str> = project["root_packages"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    for source_root in project["source_roots"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
    {
        let relative = if source_root == "." {
            Some(path)
        } else if path == source_root {
            Some("")
        } else {
            path.strip_prefix(source_root)
                .and_then(|rest| rest.strip_prefix('/'))
        };
        let Some(relative) = relative else {
            continue;
        };
        if relative.is_empty() || relative == "." {
            // `Path(".").with_suffix("")` raises in the Python engine.
            return Err(());
        }
        let mut parts: Vec<&str> = relative
            .split('/')
            .filter(|part| !part.is_empty() && *part != ".")
            .collect();
        if let Some(last) = parts.last_mut() {
            *last = without_suffix(last);
        }
        if parts.first().is_some_and(|first| roots.contains(first)) {
            if parts.last() == Some(&"__init__") {
                parts.pop();
            }
            return Ok(Some(parts.join(".")));
        }
        return Ok(None);
    }
    Ok(None)
}

/// `PurePath.with_suffix("")` for one name.
fn without_suffix(name: &str) -> &str {
    match name.rfind('.') {
        Some(index) if index > 0 && index < name.len() - 1 => &name[..index],
        _ => name,
    }
}

/// Whether the rule layers enable architecture/uncovered-source.
pub fn strict_coverage(layers: &[Value]) -> bool {
    layers
        .iter()
        .rev()
        .find_map(|layer| layer.get(STRICT_COVERAGE))
        .and_then(raw_value)
        == Some("on")
}

/// `_entries`: selectors resolved to their winning settings; each issue the
/// Python settings would report is counted.
fn entries(
    catalog: &Catalog,
    raw: &Value,
    excluded: &HashSet<&str>,
    issues: &mut usize,
) -> Entries {
    let mut result = Entries::new();
    let Some(raw) = raw.as_object() else {
        return result;
    };
    for (key, value) in raw {
        for (field, rule) in TEST_PARAMETERS
            .iter()
            .map(|&(_, rule, field)| (field, rule))
            .chain([("min_keys", "modeling/anonymous-dict-return")])
        {
            if !value[field].is_null() && key != rule {
                *issues += 1;
            }
        }
        let Some(max) = entry_max(value).filter(|_| value.is_object()) else {
            continue;
        };
        if catalog.broad_selection(key).is_some() {
            *issues += 1;
        } else if let Some(code) = catalog.code_of(key) {
            match LIMIT_RULES.iter().find(|(_, limit, _)| *limit == code) {
                None => *issues += 1,
                Some(_) => {
                    let minimum = match code {
                        "complexity/excess-boolean-terms"
                        | "complexity/excess-branch-statements"
                        | "complexity/excess-comprehension-steps"
                        | "layout/excess-module-name-parts" => 1,
                        _ => 0,
                    };
                    if max.as_i64().is_none_or(|max| max < minimum) {
                        *issues += 1;
                    }
                }
            }
        } else if raw_value(value).is_none() {
            *issues += 1;
        }
    }
    let set: Vec<(&String, &str)> = raw
        .iter()
        .filter_map(|(key, value)| {
            raw_value(value)
                .filter(|value| !value.is_empty())
                .map(|value| (key, value))
        })
        .collect();
    let mut broad: Vec<(u8, &String, Vec<&str>, &str)> = set
        .iter()
        .filter_map(|(key, value)| {
            catalog
                .broad_selection(key)
                .map(|(level, codes)| (level, *key, codes, *value))
        })
        .collect();
    broad.sort_by(|left, right| (left.0, left.1).cmp(&(right.0, right.1)));
    for (_, key, codes, value) in broad {
        let reason = has_reason(&raw[key.as_str()]);
        if value != "off" {
            *issues += 1;
            continue;
        }
        for code in codes {
            if !excluded.contains(code) {
                result.insert(
                    code.to_owned(),
                    Setting {
                        enabled: false,
                        reason,
                    },
                );
            }
        }
    }
    let mut individual: BTreeSet<&str> = BTreeSet::new();
    for (key, value) in set {
        if catalog.broad_selection(key).is_some() {
            continue;
        }
        match catalog.code_of(key) {
            None => *issues += 1,
            Some(code) if individual.contains(code) => *issues += 1,
            Some(code) => {
                individual.insert(code);
                result.insert(
                    code.to_owned(),
                    Setting {
                        enabled: value == "on",
                        reason: has_reason(&raw[key.as_str()]),
                    },
                );
            }
        }
    }
    result
}

/// Whether a rule entry states a reason.
fn has_reason(setting: &Value) -> bool {
    setting
        .get("reason")
        .is_some_and(|reason| !reason.is_null())
}
