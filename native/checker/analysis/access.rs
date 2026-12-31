//! Import permissions shared by diagnostic rules and suggested references.
use super::architecture::{ArchitectureModel, ModuleInfo, ModuleKind};
use crate::checker::config::architecture::ReservedLibrary;
use crate::checker::contracts::Contracts;
use crate::checker::patterns::{is_within, selects};

pub(crate) fn may_depend_on<'m>(model: &'m ArchitectureModel<'_>, layer: &str) -> &'m [String] {
    model
        .config
        .layer(layer)
        .map_or(&[], |layer| &layer.may_depend_on)
}

/// The target's layer if `source` must not import `target`.
pub(crate) fn forbidden_layer<'t>(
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

pub(crate) fn feature_pair<'a>(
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
fn permits_dependency(model: &ArchitectureModel<'_>, importer: &str, module: &str) -> bool {
    let part = model.part_for(importer);
    let (Some(source), Some(target)) = (part.info(importer), part.info(module)) else {
        return false;
    };
    if !part.owns(module)
        || forbidden_layer(part, &source, Some(&target)).is_some()
        || shared_feature(part, &source, &target).is_some()
        || composition_leak(part, &source, &target)
    {
        return false;
    }
    forbidden_feature(part, &source, &target).is_none()
}

pub(crate) fn forbidden_feature<'a>(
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

pub(crate) fn shared_feature<'t>(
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

pub(crate) fn composition_leak(
    model: &ArchitectureModel<'_>,
    source: &ModuleInfo,
    target: &ModuleInfo,
) -> bool {
    source.kind != ModuleKind::CompositionRoot
        && !source.wiring
        && (target.kind == ModuleKind::CompositionRoot || target.wiring)
        && !wiring_facade(model, source, target)
}

/// A feature or package initializer may export its own provider module.
pub(crate) fn wiring_facade(
    model: &ArchitectureModel<'_>,
    source: &ModuleInfo,
    target: &ModuleInfo,
) -> bool {
    if !target.wiring {
        return false;
    }
    let parent = target
        .name
        .rsplit_once('.')
        .map_or(target.name.as_str(), |(parent, _)| parent);
    source.name == parent
        || target.feature.as_ref().is_some_and(|feature| {
            source.feature.as_ref() == Some(feature)
                && source.name == model.feature_package_for(feature)
        })
}

/// The reservation that keeps `importer` from importing `name`.
pub(crate) fn withheld<'m>(
    model: &'m ArchitectureModel<'_>,
    importer: &str,
    name: &str,
) -> Option<&'m ReservedLibrary> {
    let reserved = model.config.reservation(name)?;
    let info = model.info(importer);
    let layer = info.as_deref().and_then(|info| info.layer.as_deref());
    (!model.config.permits_library(importer, layer, name)).then_some(reserved)
}

/// Check a known type against direct import restrictions before recommending it.
pub(crate) fn permits_reference(
    model: &ArchitectureModel<'_>,
    contracts: &Contracts<'_>,
    importer: &str,
    qualified: &str,
) -> bool {
    let Some((module, symbol)) = qualified.rsplit_once('.') else {
        return false;
    };
    if withheld(model.part_for(importer), importer, qualified).is_some()
        || !permits_dependency(model, importer, module)
    {
        return false;
    }
    for contract in &contracts.resolved {
        if !is_within(module, contract.package) {
            continue;
        }
        if !is_within(importer, contract.package)
            && (!contract.exposes(module) || contract.restriction(importer, module).is_some())
        {
            return false;
        }
        if contract.spec.symbols.iter().any(|rule| {
            selects(&rule.consumer, importer)
                && contract.qualify(&rule.entry) == module
                && !rule.allowed.iter().any(|allowed| allowed == symbol)
        }) {
            return false;
        }
    }
    true
}
