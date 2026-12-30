//! Layer, feature, third-party, shared and composition-root boundaries.
use super::{
    BoundaryImport, GraphContext, ImportFinding, import_links, import_violation, join, skip_import,
};
use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo, ModuleKind};
use crate::checker::analysis::imports::ImportDetail;
use crate::checker::analysis::stdlib::is_stdlib;
use crate::checker::config::architecture::{
    Architecture, ImporterPolicy, MissingGrant, ThirdParty,
};
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::{Value, json};
use std::borrow::Cow;
use std::collections::{HashMap, HashSet};

const SHARED_MAY_IMPORT: &str = "shared code and third-party packages, no feature";
const CENTRAL_MAY_IMPORT: &str =
    "shared code, central modules of its layers and third-party packages, no feature";

pub fn check_layers(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    imports: &[BoundaryImport<'_>],
) -> Vec<Violation> {
    let model = context.model;
    let mut found = Vec::new();
    for item in imports {
        if item.target.external || skip_import(context, item.first) {
            continue;
        }
        let Some(source) = model.info(&item.first.importer) else {
            continue;
        };
        let target = model.info(&item.target.imported);
        let Some(target_layer) = forbidden_layer(model, &source, target.as_deref()) else {
            continue;
        };
        let layer = source.layer.as_deref().unwrap_or_default();
        let allowed = may_depend_on(model, layer);
        let via = if item.chain.is_empty() {
            ""
        } else {
            " (indirectly)"
        };
        let detail = item.detail();
        found.push(import_violation(
            rule,
            context,
            &detail,
            ImportFinding {
                message: format!("{layer} must not depend on {target_layer}{via}"),
                expected: json!({"may_depend_on": allowed}),
                hint: Some(layer_hint(layer, allowed, &item.chain)),
                chain: item.links(),
                edge: None,
            },
        ));
    }
    found
}

fn may_depend_on<'m>(model: &'m ArchitectureModel<'_>, layer: &str) -> &'m [String] {
    model
        .config
        .layer(layer)
        .map_or(&[], |layer| &layer.may_depend_on)
}

/// The target's layer if `source` must not import `target`.
fn forbidden_layer<'t>(
    model: &ArchitectureModel<'_>,
    source: &ModuleInfo,
    target: Option<&'t ModuleInfo>,
) -> Option<&'t str> {
    let target = target?;
    if source.wiring || !(source.in_grid() && target.in_grid()) {
        return None;
    }
    let source_layer = source.layer.as_deref()?;
    let target_layer = target.layer.as_deref()?;
    if source_layer == target_layer {
        return None;
    }
    // Across features architecture/cross-feature-import decides; a central module shares its layer rules with all.
    if source.feature != target.feature && !(source.central || target.central) {
        return None;
    }
    if may_depend_on(model, source_layer)
        .iter()
        .any(|layer| layer == target_layer)
    {
        return None;
    }
    Some(target_layer)
}

fn layer_hint(layer: &str, allowed: &[String], chain: &[&ImportDetail]) -> String {
    if allowed.is_empty() && chain.is_empty() {
        return format!(
            "{layer} depends on no other layer. Define what it needs as an abstraction in \
             {layer} and implement it in an outer layer."
        );
    }
    let allowed = join(allowed);
    if let Some((_, through)) = chain.split_last() {
        let through: Vec<String> = through.iter().map(|link| link.imported.clone()).collect();
        return format!(
            "The dependency goes through {}; break the chain or move the code into a layer \
             {layer} may use ({allowed}).",
            join(&through)
        );
    }
    format!(
        "Move what {layer} needs into a layer it may depend on ({allowed}), or invert the \
         dependency behind an abstraction."
    )
}

pub(super) fn feature_pair<'a>(
    source: &'a ModuleInfo,
    target: &'a ModuleInfo,
) -> Option<(&'a str, &'a str)> {
    if source.wiring || !(source.in_grid() && target.in_grid()) {
        return None;
    }
    let from = source.feature.as_deref()?;
    let to = target.feature.as_deref()?;
    (from != to).then_some((from, to))
}

/// Layer and feature boundaries belong to the importing workspace member.
pub(super) fn permits_dependency(
    model: &ArchitectureModel<'_>,
    importer: &str,
    module: &str,
) -> bool {
    let part = model.part_for(importer);
    let (Some(source), Some(target)) = (part.info(importer), part.info(module)) else {
        return false;
    };
    if !part.owns(module)
        || forbidden_layer(part, &source, Some(&target)).is_some()
        || shared_feature(part, &source, &target).is_some()
        || super::composition::composition_leak(part, &source, &target)
    {
        return false;
    }
    forbidden_feature(part, &source, &target).is_none()
}

fn forbidden_feature<'a>(
    model: &ArchitectureModel<'_>,
    source: &'a ModuleInfo,
    target: &'a ModuleInfo,
) -> Option<(&'a str, &'a str)> {
    if !model.config.cross_feature.deny_by_default {
        return None;
    }
    let (from, to) = feature_pair(source, target)?;
    let layers = source.layer.as_deref().zip(target.layer.as_deref());
    if layers.is_some_and(|(a, b)| model.config.permits_cross_feature((from, a), (to, b))) {
        return None;
    }
    Some((from, to))
}

/// An import from one feature into another.
struct Crossing<'a> {
    source: &'a str,
    target: &'a str,
    /// Both layers; `None` when a module sits outside them.
    layers: Option<(&'a str, &'a str)>,
}

/// Why the policy rejects a crossing and what to do about it.
struct Refusal {
    reason: String,
    expected: Value,
    hints: Vec<String>,
    /// The policy change that would permit the import.
    decision: Option<String>,
}

impl Crossing<'_> {
    fn refused_by_pair(&self, config: &Architecture) -> Refusal {
        let Self { source, target, .. } = self;
        // Other features' allowances cannot apply, and repeating them made each
        // finding as long as the whole policy.
        let allowed = config.cross_feature.labels_from(source);
        let hints = if allowed.is_empty() {
            Vec::new()
        } else {
            vec![format!("Use an allowed pair ({}).", join(&allowed))]
        };
        Refusal {
            reason: String::new(),
            expected: json!({"cross_feature_allow": allowed}),
            hints,
            decision: self.layers.map(|(from, to)| {
                format!(
                    "allow it under architecture.cross_feature.allow as {{from: \
                     {source}.{from}, to: {target}.{to}}}"
                )
            }),
        }
    }

    fn refused_by_feature(&self, config: &Architecture) -> Refusal {
        let Self { source, target, .. } = self;
        let cross = &config.cross_feature;
        let missing = self.layers.map_or_else(Vec::new, |(from, to)| {
            config.missing_grants((source, from), (target, to))
        });
        let (from, to) = self.layers.unwrap_or_default();
        let reasons: Vec<String> = missing
            .iter()
            .map(|grant| match grant {
                MissingGrant::Dependency => format!("{source} does not depend on {target}"),
                MissingGrant::Exposure => format!("{target} does not expose {to}"),
                MissingGrant::Layer => format!("layer {from} must not import {to}"),
            })
            .collect();
        let exposed = cross.exposed_by(target);
        let usable: Vec<String> = exposed
            .iter()
            .filter(|layer| self.layers.is_none() || config.may_import_layer(from, layer))
            .map(|layer| format!("{target}.{layer}"))
            .collect();
        let hints = if usable.is_empty() || missing.contains(&MissingGrant::Dependency) {
            Vec::new()
        } else {
            vec![format!("Import {} instead.", join(&usable))]
        };
        let changes: Vec<String> = missing
            .iter()
            .filter_map(|grant| match grant {
                MissingGrant::Dependency => Some(format!(
                    "add {target} to architecture.cross_feature.dependencies.{source}"
                )),
                MissingGrant::Exposure => Some(format!(
                    "add {to} to architecture.cross_feature.exposes.{target}"
                )),
                MissingGrant::Layer => None,
            })
            .collect();
        // Neither list can lift a layer rule, so suggesting them would mislead.
        let liftable = !changes.is_empty() && !missing.contains(&MissingGrant::Layer);
        Refusal {
            reason: if reasons.is_empty() {
                String::new()
            } else {
                format!(": {}", reasons.join("; "))
            },
            expected: json!({
                "dependencies": cross.dependencies_of(source),
                "exposes": exposed,
            }),
            hints,
            decision: liftable.then(|| changes.join(" and ")),
        }
    }
}

pub fn check_cross_feature(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    imports: &[BoundaryImport<'_>],
) -> Vec<Violation> {
    let config = context.model.config;
    let cross = &config.cross_feature;
    if !cross.deny_by_default {
        return Vec::new();
    }
    let mut found = Vec::new();
    for item in imports {
        if item.target.external || skip_import(context, item.first) {
            continue;
        }
        let (Some(source), Some(target)) = (
            context.model.info(&item.first.importer),
            context.model.info(&item.target.imported),
        ) else {
            continue;
        };
        let Some((source_feature, target_feature)) =
            forbidden_feature(context.model, &source, &target)
        else {
            continue;
        };
        let layers = source.layer.as_deref().zip(target.layer.as_deref());
        let pair = format!(
            "{} -> {}",
            source.layer.as_deref().unwrap_or("(feature root)"),
            target.layer.as_deref().unwrap_or("(feature root)")
        );
        let crossing = Crossing {
            source: source_feature,
            target: target_feature,
            layers,
        };
        let Refusal {
            reason,
            expected,
            mut hints,
            decision,
        } = if cross.by_feature() {
            crossing.refused_by_feature(config)
        } else {
            crossing.refused_by_pair(config)
        };
        if let Some(shared) = config.shared.first() {
            hints.push(format!("Move the shared concept into {shared}."));
        }
        hints.extend(decision.map(|change| {
            format!(
                "If {source_feature} may rely on {target_feature}, that is a policy decision \
                 rather than a bug: {change}."
            )
        }));
        let detail = item.detail();
        found.push(import_violation(
            rule,
            context,
            &detail,
            ImportFinding {
                message: format!(
                    "feature {source_feature} must not import feature {target_feature} \
                     ({pair}){reason}"
                ),
                expected,
                hint: (!hints.is_empty()).then(|| hints.join(" ")),
                chain: item.links(),
                edge: None,
            },
        ));
    }
    found
}

pub fn check_third_party(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    imports: &[BoundaryImport<'_>],
) -> Vec<Violation> {
    let mut reported: HashSet<(&str, &str)> = HashSet::new();
    // A module reaches many names of one owner, and all of them share its chain.
    let mut chains: HashMap<(&str, &str), Option<Vec<&ImportDetail>>> = HashMap::new();
    let mut own_paths: HashMap<&str, Vec<Vec<&ImportDetail>>> = HashMap::new();
    let mut found = Vec::new();
    for item in imports {
        if !item.target.external
            || is_stdlib(&item.target.imported)
            || skip_import(context, item.first)
        {
            continue;
        }
        let Some(source) = context.model.info(&item.first.importer) else {
            continue;
        };
        if !source.in_grid() {
            continue;
        }
        let Some(layer) = source.layer.as_deref() else {
            continue;
        };
        let Some(policy) = context.model.config.layer(layer).map(|l| &l.third_party) else {
            continue;
        };
        let names = imported_names(item.target);
        if !policy.denies(&names) {
            continue;
        }
        let mut chain = Cow::Borrowed(&item.chain);
        let mut first = item.first;
        // Wiring joins layers. Leave a framework imported by another layer
        // to that layer's own policy, keeping direct and same-layer checks.
        if source.wiring && !item.chain.is_empty() && owned_elsewhere(context, layer, item.target) {
            // The shortest path may hide one through a helper of this layer.
            let paths = own_paths
                .entry(&item.first.importer)
                .or_insert_with(|| paths_in_layer(context, &item.first.importer, layer));
            let Some(path) = paths.iter().find(|path| {
                path.last().is_some_and(|last| {
                    last.imported == item.target.imported && last.names == item.target.names
                })
            }) else {
                continue;
            };
            first = path[0];
            chain = Cow::Owned(path.clone());
        }
        if !item.chain.is_empty()
            && let Some(owner) = indirect_owner(context, &names)
        {
            // Reaching the dependency through an allowed importer needs no grant; a
            // path around every allowed importer still does.
            let around = chains
                .entry((&item.first.importer, &owner.name))
                .or_insert_with(|| chain_around(context, &item.first.importer, owner));
            let Some(path) = around else {
                continue;
            };
            chain = Cow::Owned(path.clone());
        }
        let key = (item.first.importer.as_str(), item.target.imported.as_str());
        if !item.chain.is_empty() && reported.contains(&key) {
            continue;
        }
        reported.insert(key);
        let detail = BoundaryImport {
            first,
            target: item.target,
            chain: chain.to_vec(),
        }
        .detail();
        let (mut message, expected, hint) = if item.target.leaves_top_level_package() {
            outside_package(layer, &detail, &chain)
        } else if let Some(source) = &policy.default_source {
            let package = detail.top_level();
            let mut expected = third_party_expected(policy);
            expected["default_source"] = json!(source);
            (
                format!(
                    "{layer} must not import {package} (inherits default_third_party: deny from {source})"
                ),
                expected,
                format!(
                    "For an open outer layer set third_party: {{{layer}: allow}}. For a closed layer, grant only the needed packages with third_party: {{{layer}: {{allow: [{package}]}}}} or move the import to an allowed layer."
                ),
            )
        } else {
            (
                third_party_message(layer, &detail, policy),
                third_party_expected(policy),
                third_party_hint(context, &detail, layer),
            )
        };
        if !item.chain.is_empty() {
            message.push_str(" (indirectly)");
        }
        found.push(import_violation(
            rule,
            context,
            &detail,
            ImportFinding {
                message,
                expected,
                hint: Some(hint),
                chain: import_links(&chain),
                edge: None,
            },
        ));
    }
    found
}

/// Whether a layer other than `layer` makes this third-party import and allows it.
fn owned_elsewhere(context: &GraphContext<'_>, layer: &str, detail: &ImportDetail) -> bool {
    let Some(owner) = context.model.info(&detail.importer) else {
        return false;
    };
    owner
        .layer
        .as_deref()
        .filter(|other| *other != layer)
        .and_then(|other| context.model.config.layer(other))
        .is_some_and(|other| !other.third_party.denies(&imported_names(detail)))
}

/// The indirect paths from `module` to third-party imports no other layer owns.
fn paths_in_layer<'a>(
    context: &GraphContext<'a>,
    module: &str,
    layer: &str,
) -> Vec<Vec<&'a ImportDetail>> {
    let model = context.model;
    let mut paths = context.imports.shortest_chains_from(
        module,
        model.config.import_graph.include_type_checking,
        model.scope_roots(),
    );
    paths.retain(|path| {
        path.len() > 1
            && path
                .last()
                .is_some_and(|last| last.external && !owned_elsewhere(context, layer, last))
    });
    paths
}

/// The importer policy with `indirect: allow` that governs every one of `names`.
fn indirect_owner<'c>(context: &GraphContext<'c>, names: &[&str]) -> Option<&'c ImporterPolicy> {
    context
        .request
        .architecture
        .importers
        .iter()
        .filter(|policy| policy.indirect_allowed)
        .find(|policy| names.iter().all(|name| policy.governs(name).is_some()))
}

/// The shortest chain from `module` to a dependency of `owner` that enters no
/// allowed importer of `owner`.
fn chain_around<'a>(
    context: &GraphContext<'a>,
    module: &str,
    owner: &ImporterPolicy,
) -> Option<Vec<&'a ImportDetail>> {
    let model = context.model;
    context.imports.shortest_chain_avoiding(
        module,
        model.config.import_graph.include_type_checking,
        model.scope_roots(),
        |entered| !owner.allows(entered),
        |detail| {
            !skip_import(context, detail)
                && imported_names(detail)
                    .iter()
                    .any(|name| owner.governs(name).is_some())
        },
    )
}

fn imported_names(detail: &ImportDetail) -> Vec<&str> {
    if detail.names.is_empty() {
        vec![detail.imported.as_str()]
    } else {
        detail.names.iter().map(String::as_str).collect()
    }
}

/// The message, expectation and hint for a relative import that names no module. No
/// third-party permission can allow it.
fn outside_package(
    layer: &str,
    detail: &ImportDetail,
    chain: &[&ImportDetail],
) -> (String, Value, String) {
    let written = &detail.imported;
    let importer = chain.last().map_or(&detail.importer, |link| &link.importer);
    let package = importer.split('.').next().unwrap_or_default();
    (
        format!(
            "{layer} must not import from {written} (it leaves the top-level package {package})"
        ),
        json!({"top_level_package": package}),
        format!(
            "A relative import in {importer} cannot leave {package}. Import the module by its \
             absolute name or move it into {package}. If {package} lies inside another package, \
             name that package in project.root_packages."
        ),
    )
}

fn third_party_message(layer: &str, detail: &ImportDetail, policy: &ThirdParty) -> String {
    let package = detail.top_level();
    if policy.deny_by_default {
        let suffix = if policy.allow.is_empty() {
            format!("{layer} allows no third-party packages")
        } else {
            format!("{layer} allows only: {}", policy.allow.join(", "))
        };
        return format!("{layer} must not import {package} ({suffix})");
    }
    format!(
        "{layer} must not import {package} (denied: {})",
        join(&policy.deny)
    )
}

fn third_party_expected(policy: &ThirdParty) -> Value {
    if policy.deny_by_default {
        json!({"third_party": {"default": "deny", "allow": policy.allow}})
    } else {
        json!({"third_party": {"default": "allow", "deny": policy.deny}})
    }
}

fn third_party_hint(context: &GraphContext<'_>, detail: &ImportDetail, layer: &str) -> String {
    let names = imported_names(detail);
    let welcoming: Vec<String> = context
        .model
        .config
        .layers
        .iter()
        .filter(|candidate| candidate.name != layer && !candidate.third_party.denies(&names))
        .map(|candidate| candidate.name.clone())
        .collect();
    let package = detail.top_level();
    if welcoming.is_empty() {
        return format!("No layer allows {package}; add it to a layer's third_party policy.");
    }
    format!(
        "Keep {package} in a layer that allows it ({}) and let {layer} depend on an abstraction.",
        join(&welcoming)
    )
}

fn shared_feature<'t>(
    model: &ArchitectureModel<'_>,
    source: &ModuleInfo,
    target: &'t ModuleInfo,
) -> Option<&'t str> {
    // The features root may re-export its features as their facade.
    if source.kind != ModuleKind::Shared
        && (!source.central || model.is_features_root(&source.name))
    {
        return None;
    }
    target.feature.as_deref().filter(|_| target.in_grid())
}

pub fn check_shared(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    imports: &[BoundaryImport<'_>],
) -> Vec<Violation> {
    let mut found = Vec::new();
    for item in imports {
        if item.target.external || skip_import(context, item.first) {
            continue;
        }
        let (Some(source), Some(target)) = (
            context.model.info(&item.first.importer),
            context.model.info(&item.target.imported),
        ) else {
            continue;
        };
        let Some(feature) = shared_feature(context.model, &source, &target) else {
            continue;
        };
        let (kind, may_import) = if source.kind == ModuleKind::Shared {
            ("shared", SHARED_MAY_IMPORT)
        } else {
            ("central", CENTRAL_MAY_IMPORT)
        };
        let importer = &item.first.importer;
        let detail = item.detail();
        found.push(import_violation(
            rule,
            context,
            &detail,
            ImportFinding {
                message: format!("{kind} module {importer} must not import feature {feature}"),
                expected: json!({"may_import": may_import}),
                hint: Some(format!(
                    "Move what {importer} needs out of {feature} into {kind} code, or move \
                     {importer} into the {feature} feature."
                )),
                chain: item.links(),
                edge: None,
            },
        ));
    }
    found
}
