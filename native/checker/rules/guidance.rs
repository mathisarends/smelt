//! The instruction each rule gives for a target: its catalog text, or one that
//! names the limits, layers and conventions configured there.
use super::structure::naming;
use super::{
    boolean_conditions, branch_statements, comprehensions, constructors, dependencies::fanout,
    dict_returns, enum_styles, headers, private_definitions, reexport_convention, tuples,
};
use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo, ModuleKind};
use crate::checker::analysis::ordering::OrderingConfig;
use crate::checker::analysis::python_target::PythonTargets;
use crate::checker::config::Request;
use crate::checker::contracts::Contracts;
use crate::checker::files::FileIndex;
use crate::checker::patterns::{is_within, selects};
use crate::checker::settings::CatalogRule;
use serde_json::Value;
use std::path::PathBuf;

/// Where an instruction applies. A test file has a path but no module.
pub struct Site<'a> {
    pub request: &'a Request,
    pub files: &'a FileIndex,
    pub contracts: &'a Contracts<'a>,
    pub python: &'a PythonTargets,
    /// The architecture that classifies the module.
    pub model: &'a ArchitectureModel<'a>,
    /// The dotted module; empty outside one.
    pub module: &'a str,
    pub path: Option<&'a str>,
    pub info: Option<&'a ModuleInfo>,
}

impl<'a> Site<'a> {
    fn policy(&self, option: &str) -> Option<&'a Value> {
        self.contracts
            .policy_for(self.module, option)
            .map(|origin| origin.value)
    }

    fn mode(&self, option: &str) -> Option<&'a str> {
        self.policy(option)?.as_str()
    }

    fn names(&self, option: &str) -> Vec<&'a str> {
        self.policy(option).map(texts).unwrap_or_default()
    }

    fn limit(&self, option: &str, default: usize) -> usize {
        self.contracts.threshold(self.module, option, default)
    }

    /// Whether the package forbids a future annotations import, if it has a policy.
    fn forbids_future_annotations(&self) -> Option<bool> {
        let root = &self.files.root;
        // The Python version of a directory is the one its files run on.
        let source = match self.path {
            Some(path) if path.ends_with(".py") => root.join(path),
            Some(path) => root.join(path).join("__init__.py"),
            None => PathBuf::from(root).join("__init__.py"),
        };
        headers::future_policy(self.contracts, self.python, self.module, &source)
            .map(|policy| policy.prohibited)
    }
}

/// Writes the instruction of one rule for a site; `None` when nothing applies.
type Guidance = fn(&CatalogRule, &Site<'_>) -> Option<String>;

/// The rules whose instruction depends on the target.
const VARYING: [(&str, Guidance); 43] = [
    ("api/forbidden-module-import", entry_points),
    ("api/reexport-convention", reexports),
    ("architecture/cross-feature-import", foreign_features),
    ("architecture/forbidden-layer-dependency", layer_imports),
    ("architecture/shared-imports-feature", feature_imports),
    ("architecture/unknown-layer", declared_layers),
    ("complexity/excess-boolean-nesting", boolean_nesting),
    ("complexity/excess-boolean-terms", boolean_terms),
    ("complexity/excess-branch-statements", branch_statements),
    ("complexity/excess-comprehension-steps", comprehension_steps),
    (
        "complexity/excess-constructor-decisions",
        constructor_decisions,
    ),
    (
        "complexity/excess-constructor-parameters",
        constructor_parameters,
    ),
    ("complexity/excess-module-imports", module_imports),
    (
        "complexity/excess-positional-parameters",
        positional_parameters,
    ),
    ("complexity/excess-private-definitions", private_definitions),
    ("idioms/prefer-match-type-dispatch", type_dispatch),
    ("layout/definition-order", definition_order),
    ("layout/excess-module-name-parts", module_name_parts),
    ("layout/forbidden-comment", comments),
    ("layout/forbidden-directory", directory_names),
    ("layout/forbidden-docstring", docstrings),
    ("layout/import-style-convention", import_style),
    ("layout/module-docstring-convention", module_docstrings),
    ("layout/module-logger-name-convention", module_logger),
    ("layout/module-name-convention", module_names),
    ("layout/workspace-layout-convention", workspace_layout),
    ("modeling/anonymous-dict-return", dict_returns),
    ("modeling/anonymous-tuple-record", tuple_records),
    ("modeling/discriminator-name-convention", discriminator_name),
    ("modeling/forbidden-class-affix", class_affixes),
    ("modeling/misplaced-discriminator", discriminator_position),
    ("modeling/missing-dataclass-option", dataclass_options),
    ("modeling/prefer-domain-exception", domain_exceptions),
    ("modeling/prefer-project-base-class", project_bases),
    ("modeling/str-enum-value-convention", enum_values),
    ("tests/excess-patches", test_patches),
    ("tests/independent-case-loop", case_loops),
    ("tests/missing-case-id", case_ids),
    ("tests/parameter-dependent-branch", dependent_branches),
    ("tests/unbounded-wait", unbounded_waits),
    ("typing/forbidden-future-annotations", forbidden_future),
    ("typing/redundant-future-annotations", redundant_future),
    ("visibility/prefer-private-symbol", private_symbols),
];

/// What `rule` asks for at `site`; `None` when it asks for nothing there.
pub fn instruction(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    if rule.category == "project" {
        return project_rule(rule, site);
    }
    match VARYING.iter().find(|(code, _)| *code == rule.code) {
        Some((_, guidance)) => guidance(rule, site),
        None => Some(rule.instruction.clone()),
    }
}

/// Apply the same selector scope as the source check.
fn project_rule(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let plan = site
        .request
        .plans
        .iter()
        .find(|plan| plan.code == rule.code)?;
    let layer = site.info.and_then(|info| info.layer.as_deref());
    plan.scope
        .matches(site.module, layer, &site.request.workspace_packages)
        .then(|| plan.hint.clone())
}

fn entry_points(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let mut instructions = Vec::new();
    for contract in &site.contracts.resolved {
        if is_within(site.module, contract.package) {
            continue;
        }
        let Some(policy) = contract
            .spec
            .public_by_consumer
            .iter()
            .find(|policy| selects(&policy.consumer, site.module))
        else {
            continue;
        };
        let allowed = contract.permitted_entries(site.module, policy);
        if allowed.is_empty() {
            instructions.push(format!("Do not import {}", contract.package));
        } else {
            instructions.push(format!(
                "Import {} only through {}",
                contract.package,
                allowed.join(" or ")
            ));
        }
    }
    if instructions.is_empty() {
        return Some(rule.instruction.clone());
    }
    Some(instructions.join(". "))
}

fn layer_imports(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let layer = site
        .info
        .and_then(|info| site.model.config.layer(info.layer.as_deref()?));
    let Some(layer) = layer else {
        return Some(rule.instruction.clone());
    };
    let name = &layer.name;
    if layer.may_depend_on.is_empty() {
        return Some(format!("From layer {name}, import no other layer"));
    }
    Some(format!(
        "From layer {name}, import only {}; reach other layers through a port",
        listed(&layer.may_depend_on, "or")
    ))
}

/// The features and layers a module may import under `dependencies` and `exposes`.
fn foreign_features(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let config = site.model.config;
    let cross = &config.cross_feature;
    let place = site
        .info
        .filter(|info| !info.wiring && cross.deny_by_default && cross.by_feature())
        .and_then(|info| info.feature.as_deref().zip(info.layer.as_deref()));
    let Some((feature, layer)) = place else {
        return Some(rule.instruction.clone());
    };
    let usable: Vec<String> = cross
        .dependencies_of(feature)
        .iter()
        .flat_map(|target| {
            cross
                .exposed_by(target)
                .iter()
                .filter(|name| config.may_import_layer(layer, name))
                .map(move |name| format!("{target}.{name}"))
        })
        .collect();
    if usable.is_empty() {
        return Some(format!("From {feature}.{layer}, import no other feature"));
    }
    Some(format!(
        "From {feature}.{layer}, import other features only through {}",
        listed(&usable, "or")
    ))
}

fn feature_imports(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let Some(info) = site.info else {
        return site.model.has_features().then(|| rule.instruction.clone());
    };
    let central = info.central && !site.model.is_features_root(&info.name);
    (info.kind == ModuleKind::Shared || central)
        .then(|| "Import no feature module from this shared or central module".to_owned())
}

fn declared_layers(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let applies = match site.info {
        Some(info) => info.feature.is_some(),
        None => site.model.has_features(),
    };
    applies.then(|| rule.instruction.clone())
}

fn reexports(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let style = site
        .mode("reexports")
        .unwrap_or(reexport_convention::DEFAULT_STYLE);
    let instruction = match style {
        "all" => "Re-export in __init__.py with plain imports listed in __all__",
        "alias" => "Re-export in __init__.py with same-name aliases (from .x import A as A)",
        _ => return None,
    };
    Some(instruction.to_owned())
}

fn boolean_nesting(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit("max_boolean_nesting", boolean_conditions::DEFAULT_NESTING);
    let noun = if limit == 1 { "switch" } else { "switches" };
    Some(format!(
        "Allow at most {limit} {noun} between and/or operators per path in a condition"
    ))
}

fn boolean_terms(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit("max_boolean_terms", boolean_conditions::DEFAULT_TERMS);
    Some(format!(
        "Use at most {} per condition and name separate decisions",
        counted(limit, "term")
    ))
}

fn branch_statements(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit("max_branch_statements", branch_statements::DEFAULT_LIMIT);
    Some(format!(
        "Keep each if, elif, else and case branch in a function to at most {}; \
         move a longer branch into a named function or exit early",
        counted(limit, "statement")
    ))
}

fn comprehension_steps(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit("max_comprehension_loops", comprehensions::DEFAULT_LIMIT);
    Some(format!(
        "Use at most {} and one simple filter per comprehension; \
         write a loop or name the per-item decision otherwise",
        counted(limit, "for clause")
    ))
}

fn constructor_decisions(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit("max_constructor_decisions", constructors::DEFAULT_LIMIT);
    Some(format!(
        "Keep constructors to {}; move normalization into a named function or classmethod",
        counted(limit, "decision")
    ))
}

fn constructor_parameters(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit(
        "max_constructor_parameters",
        constructors::DEFAULT_PARAMETER_LIMIT,
    );
    Some(format!(
        "Use at most {limit} constructor dependencies or unclassified parameters"
    ))
}

fn module_imports(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit("max_module_imports", fanout::DEFAULT_MAX_MODULE_IMPORTS);
    Some(format!(
        "Import at most {limit} project modules outside the current package; \
         split by responsibility or import package facades"
    ))
}

fn positional_parameters(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let (limit, _) = site.contracts.max_positional(site.module);
    if limit == 0 {
        return Some("Make every parameter keyword-only with a leading *".to_owned());
    }
    let noun = if limit == 1 {
        "parameter"
    } else {
        "parameters"
    };
    Some(format!(
        "Accept at most {limit} positional {noun}; make the rest keyword-only with *"
    ))
}

fn private_definitions(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit(
        "max_private_definitions",
        private_definitions::DEFAULT_LIMIT,
    );
    Some(format!(
        "Keep at most {limit} private definitions per module; \
         move cohesive groups into their own module"
    ))
}

fn type_dispatch(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let policy = site.policy("type_dispatch")?;
    let branches = policy["min_branches"].as_u64()?;
    (policy["style"] == "match").then(|| {
        format!(
            "Dispatch on one subject's type with match/case once an isinstance chain \
             reaches {branches} branches"
        )
    })
}

fn definition_order(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let policy = site.policy("ordering").filter(|_| !site.module.is_empty());
    let Some(policy) = policy else {
        return Some(rule.instruction.clone());
    };
    let order = OrderingConfig::new(Some(policy));
    let mut module: Vec<&str> = order.module.iter().map(String::as_str).collect();
    if order.constants_first
        && let Some(public) = module.iter().position(|slot| *slot == "public")
    {
        module.insert(public, "uppercase literal constants");
    }
    Some(format!(
        "Order modules as {}; classes as {}",
        module.join(", "),
        order.class.join(", ")
    ))
}

fn module_name_parts(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let limit = site.limit(
        "max_module_name_parts",
        naming::DEFAULT_MAX_MODULE_NAME_PARTS,
    );
    Some(format!(
        "Use at most {} in module filenames, counting words separated by underscores",
        counted(limit, "part")
    ))
}

fn comments(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    (site.mode("comments") == Some("forbid")).then(|| rule.instruction.clone())
}

fn docstrings(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let instruction = match site.mode("docstrings")? {
        "forbid" => "Write no class or function docstrings; say it in names, types and tests",
        "interfaces" => {
            "Write no docstrings; say it in names, types and tests. Only a Protocol, its \
             members, an abstract class and its abstract methods may have one, for what the \
             signature cannot say: errors, the meaning of None, ordering or units"
        }
        _ => return None,
    };
    let readers = site.names("docstring_readers");
    let attributes = site.policy("attribute_docstring_readers").map(texts);
    let mut read = Vec::new();
    if !readers.is_empty() {
        let fields = if attributes.is_none() {
            ", with the attribute docstrings of such a class"
        } else {
            ""
        };
        read.push(format!(
            "the docstring of a class deriving from or a function decorated with {}{fields}",
            listed(&readers, "or")
        ));
    }
    if let Some(bases) = attributes.filter(|bases| !bases.is_empty()) {
        read.push(format!(
            "the attribute docstrings of a class deriving from {}",
            listed(&bases, "or")
        ));
    }
    Some(if read.is_empty() {
        instruction.to_owned()
    } else {
        format!(
            "{instruction}; docstrings read at runtime stay: {}",
            read.join(" and ")
        )
    })
}

fn import_style(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let policy = site.policy("imports")?;
    let test = site.module.is_empty() && site.path.is_some();
    if policy["style"] == "absolute" {
        if test {
            return Some("Use absolute imports, even for test helpers".to_owned());
        }
        return Some("Use absolute imports for first-party modules".to_owned());
    }
    let dots = match policy["max_relative_level"].as_u64()? {
        1 => "one dot".to_owned(),
        level => format!("{level} dots"),
    };
    if test {
        return Some(format!(
            "Use absolute imports or at most {dots} in test imports"
        ));
    }
    Some(format!(
        "Use relative imports up to {dots} inside the package; absolute beyond"
    ))
}

fn module_docstrings(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let instruction = match site.mode("module_docstrings")? {
        "require" => "Start every module with a docstring that states its purpose",
        "forbid" => "Do not write module docstrings",
        _ => return None,
    };
    Some(instruction.to_owned())
}

fn module_logger(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let name = site.mode("module_logger_name")?;
    Some(format!(
        "Name the module logger {name}: {name} = logging.getLogger(__name__)"
    ))
}

fn discriminator_name(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let name = site.mode("discriminator_name")?;
    Some(format!(
        "Name the discriminator field of every union member {name}, such as \
         {name}: Literal[\"started\"]"
    ))
}

fn discriminator_position(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let position = site.mode("discriminator_position")?;
    Some(format!(
        "Declare the discriminator of a union member as the {position} of its fields"
    ))
}

fn module_names(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let mut instructions = Vec::new();
    let names = &site.request.forbidden_names;
    if !names.is_empty() {
        instructions.push(format!(
            "Avoid the names {} except for packages explicitly listed in architecture.shared or architecture.layer_modules",
            listed(names, "or")
        ));
    }
    if site.mode("private_modules") == Some("forbid") {
        instructions.push("Name modules and packages without a leading underscore".to_owned());
    }
    (!instructions.is_empty()).then(|| instructions.join(". "))
}

fn directory_names(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let names = &site.request.project.forbidden_directories;
    (!names.is_empty()).then(|| format!("Do not create a directory named {}", listed(names, "or")))
}

fn workspace_layout(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let place = match site.request.project.workspace_layout.as_deref()? {
        "src" => "<member>/src/<member>",
        "flat" => "<member>/<member>",
        _ => return None,
    };
    Some(format!("Put each member's top-level package in {place}"))
}

fn tuple_records(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let minimum = site.limit("anonymous_tuple_min_items", tuples::DEFAULT_MIN_ITEMS);
    Some(format!(
        "Name the fields of fixed-length tuples with {minimum} or more items using a NamedTuple or frozen dataclass"
    ))
}

fn dict_returns(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let minimum = site.limit("anonymous_dict_min_keys", dict_returns::DEFAULT_MIN_KEYS);
    Some(format!(
        "Name returned records with {minimum} or more fixed keys using a dataclass, \
         a Pydantic model for validation or a TypedDict for mapping interfaces"
    ))
}

fn class_affixes(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let affixes = site
        .policy("forbidden_class_affixes")
        .map_or_else(|| naming::DEFAULT_CLASS_AFFIXES.to_vec(), texts);
    (!affixes.is_empty()).then(|| {
        format!(
            "Name classes after their responsibility without these prefixes or suffixes: {}",
            listed(&affixes, "or")
        )
    })
}

fn dataclass_options(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let options: Vec<String> = site
        .names("dataclass_options")
        .iter()
        .map(|option| format!("{option}=True"))
        .collect();
    (!options.is_empty())
        .then(|| format!("Declare dataclasses as @dataclass({})", options.join(", ")))
}

fn domain_exceptions(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let errors = site.policy("errors")?;
    let base = errors["base"].as_str()?;
    let allowed = match texts(&errors["allow"]) {
        names if names.is_empty() => String::new(),
        names => format!(" (except {})", listed(&names, "and")),
    };
    Some(format!(
        "Raise subclasses of {base} instead of builtin exceptions{allowed}"
    ))
}

fn project_bases(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let mut bases: Vec<(&String, &str)> = site
        .policy("bases")?
        .as_object()?
        .iter()
        .filter_map(|(outside, project)| Some((outside, project.as_str()?)))
        .collect();
    bases.sort_unstable();
    let instructions: Vec<String> = bases
        .iter()
        .map(|(outside, project)| format!("Inherit {project} instead of {outside}"))
        .collect();
    (!instructions.is_empty()).then(|| instructions.join("; "))
}

fn enum_values(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let style = site
        .mode("str_enum_values")
        .unwrap_or(enum_styles::DEFAULT_STYLE);
    let instruction = if style == "auto" {
        "Use auto() for StrEnum values that equal the lowercased member name"
    } else {
        "Spell StrEnum values explicitly (RED = \"red\"), not with auto()"
    };
    Some(instruction.to_owned())
}

fn test_patches(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    Some(match site.request.tests.max_patches_per_test? {
        0 => "Do not patch in tests; inject fakes instead".to_owned(),
        limit => format!("Use at most {limit} patches per test; inject fakes instead"),
    })
}

fn case_loops(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let exceptions = site.request.tests.exception_loops;
    let scope = if exceptions {
        ", also when each case expects an exception"
    } else {
        ""
    };
    Some(format!("{}{scope}", rule.instruction))
}

fn case_ids(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    Some(match site.request.tests.max_string_length {
        Some(limit) => format!(
            "Name container cases and single string or bytes inputs longer than {limit} \
             characters or bytes with pytest.param(..., id=...)"
        ),
        None => rule.instruction.clone(),
    })
}

fn dependent_branches(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    Some(if site.request.tests.expected_values {
        "Run the same checks for every case and pass conditional expected values \
         beside their inputs"
            .to_owned()
    } else {
        rule.instruction.clone()
    })
}

fn unbounded_waits(rule: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let loops = if site.request.tests.polling_loops {
        ", including loops that only yield until a state changes"
    } else {
        ""
    };
    Some(format!("{}{loops}", rule.instruction))
}

fn forbidden_future(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    site.forbids_future_annotations()?
        .then(|| "Never write from __future__ import annotations".to_owned())
}

fn redundant_future(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    (!site.forbids_future_annotations()?).then(|| {
        "Write from __future__ import annotations only when an annotation needs postponing"
            .to_owned()
    })
}

fn private_symbols(_: &CatalogRule, site: &Site<'_>) -> Option<String> {
    let boundary = site.mode("public_attribute_boundary").unwrap_or("class");
    Some(format!(
        "Keep functions, methods, constants and aliases private when only internal callers \
         or tests use them. Make data attributes used only inside their {boundary} private"
    ))
}

fn texts(value: &Value) -> Vec<&str> {
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect()
}

/// `1 part` or `2 parts`.
fn counted(count: usize, noun: &str) -> String {
    let plural = if count == 1 { "" } else { "s" };
    format!("{count} {noun}{plural}")
}

/// The names as prose: `a, b or c`.
fn listed(names: &[impl AsRef<str>], conjunction: &str) -> String {
    let names: Vec<&str> = names.iter().map(AsRef::as_ref).collect();
    match names.split_last() {
        Some((last, leading)) if !leading.is_empty() => {
            format!("{} {conjunction} {last}", leading.join(", "))
        }
        _ => names.concat(),
    }
}

#[cfg(test)]
mod tests {
    use super::{VARYING, listed};
    use crate::checker::catalog;

    #[test]
    fn varying_instructions_name_catalog_rules() {
        let rules = catalog(&[]).expect("the catalog is valid");

        for (code, _) in VARYING {
            assert!(rules.iter().any(|rule| rule.code == code), "{code}");
        }
    }

    #[test]
    fn names_read_as_prose() {
        assert_eq!(listed(&["a", "b", "c"], "or"), "a, b or c");
        assert_eq!(listed(&["a"], "or"), "a");
    }
}
