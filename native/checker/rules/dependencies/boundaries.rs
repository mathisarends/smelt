//! Layer, feature, third-party, shared and composition-root boundaries.
use super::{
    BoundaryImport, GraphContext, ImportFinding, import_links, import_violation, imported_names,
    join, skip_import,
};
use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo, ModuleKind};
use crate::checker::analysis::imports::ImportDetail;
use crate::checker::analysis::stdlib::is_stdlib;
use crate::checker::config::architecture::{Architecture, MissingGrant};
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use serde_json::{Value, json};
use std::collections::HashSet;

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
    let config = context.model.config;
    let mut reported: HashSet<(&str, &str)> = HashSet::new();
    let unowned = unowned_imports(context);
    let mut found = Vec::new();
    for item in imports {
        if !item.target.external
            || is_stdlib(&item.target.imported)
            || skip_import(context, item.first)
        {
            continue;
        }
        let importer = item.first.importer.as_str();
        let Some(layer) = grid_layer(context, importer) else {
            continue;
        };
        let Some(libraries) = config
            .layer(&layer)
            .and_then(|spec| spec.libraries.as_ref())
        else {
            continue;
        };
        let names = imported_names(item.target);
        // architecture/forbidden-importer reports the libraries a module reserves.
        if names.iter().all(|name| {
            config.reservation(name).is_some()
                || config.permits_library(importer, Some(&layer), name)
        }) {
            continue;
        }
        let key = (importer, item.target.imported.as_str());
        let (first, chain) = if item.chain.is_empty() {
            (item.first, Vec::new())
        } else {
            // Reaching the library through a module that may use it needs no permission.
            if reported.contains(&key)
                || !unowned.contains(&(item.target.imported.as_str(), &item.target.names))
            {
                continue;
            }
            let Some(path) = unowned_chain(context, importer, item.target) else {
                continue;
            };
            (path[0], path)
        };
        reported.insert(key);
        let indirect = !chain.is_empty();
        let links = import_links(&chain);
        let detail = BoundaryImport {
            first,
            target: item.target,
            chain: chain.clone(),
        }
        .detail();
        let (mut message, expected, hint) = if item.target.leaves_top_level_package() {
            outside_package(&layer, &detail, &chain)
        } else {
            (
                third_party_message(&layer, &detail, libraries),
                json!({"third_party": libraries}),
                third_party_hint(context, &detail, &layer),
            )
        };
        if indirect {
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
                chain: links,
                edge: None,
            },
        ));
    }
    found
}

/// The layer whose rules `module` follows; `None` outside the feature and layer grid.
fn grid_layer(context: &GraphContext<'_>, module: &str) -> Option<String> {
    let info = context.model.info(module)?;
    info.in_grid().then(|| info.layer.clone()).flatten()
}

/// Whether the layer of `module` lets it make this external import.
fn owns_import(context: &GraphContext<'_>, module: &str, detail: &ImportDetail) -> bool {
    grid_layer(context, module).is_some_and(|layer| {
        imported_names(detail).iter().all(|name| {
            context
                .model
                .config
                .permits_library(module, Some(&layer), name)
        })
    })
}

/// The external imports that at least one module makes without a permission. Only
/// these can reach another module by a path that needs one.
fn unowned_imports<'a>(context: &GraphContext<'a>) -> HashSet<(&'a str, &'a [String])> {
    if !context.model.config.import_graph.transitive {
        return HashSet::new();
    }
    context
        .imports
        .all_imports()
        .filter(|detail| detail.external && !owns_import(context, &detail.importer, detail))
        .map(|detail| (detail.imported.as_str(), detail.names.as_slice()))
        .collect()
}

/// The shortest indirect chain from `module` to `target` that enters no module whose
/// layer may import it.
fn unowned_chain<'a>(
    context: &GraphContext<'a>,
    module: &str,
    target: &ImportDetail,
) -> Option<Vec<&'a ImportDetail>> {
    let model = context.model;
    context.imports.shortest_chain_avoiding(
        module,
        model.config.import_graph.include_type_checking,
        model.scope_roots(),
        |entered| !owns_import(context, entered, target),
        |detail| detail.imported == target.imported && detail.names == target.names,
    )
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

fn third_party_message(layer: &str, detail: &ImportDetail, libraries: &[String]) -> String {
    let package = detail.top_level();
    let suffix = if libraries.is_empty() {
        format!("{layer} allows no third-party packages")
    } else {
        format!("{layer} allows only: {}", libraries.join(", "))
    };
    format!("{layer} must not import {package} ({suffix})")
}

fn third_party_hint(context: &GraphContext<'_>, detail: &ImportDetail, layer: &str) -> String {
    let names = imported_names(detail);
    let config = context.model.config;
    let welcoming: Vec<String> = config
        .layers
        .iter()
        .filter(|other| {
            other.name != layer
                && names
                    .iter()
                    .all(|name| config.permits_library(&detail.importer, Some(&other.name), name))
        })
        .map(|other| other.name.clone())
        .collect();
    let package = detail.top_level();
    if welcoming.is_empty() {
        return format!(
            "No layer may import {package}. List it in architecture.third_party for {layer}, or \
             for the one module that should use it."
        );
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
