from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from smelt.config.architecture import LayerBinding
from smelt.config.patterns import module_matches, module_prefixes

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from smelt.config.architecture import (
        ArchitectureConfig,
        FeaturesConfig,
        LayerConfig,
    )
    from smelt.config.models import SmeltConfig


class ModuleKind(StrEnum):
    FEATURE = "feature"
    SHARED = "shared"
    COMPOSITION_ROOT = "composition_root"
    UNCLASSIFIED = "unclassified"


@dataclass(frozen=True, slots=True)
class ModuleInfo:
    """Where a module sits in the architecture.

    ``kind`` is ``FEATURE`` for every module in the feature/layer grid. When no
    features are configured, the grid spans the root packages and ``feature`` is None.
    A ``central`` module sits outside the features but in a layer
    through an explicit module binding, so layer rules apply to it as well.
    """

    name: str
    kind: ModuleKind
    feature: str | None = None
    layer: str | None = None
    wiring: bool = False
    central: bool = False
    layer_binding: LayerBinding | None = field(
        default=None, kw_only=True, compare=False
    )


@dataclass(frozen=True, slots=True)
class FeatureInfo:
    name: str
    package: str


def is_within(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


@dataclass(frozen=True, slots=True)
class ArchitectureModel:
    """Where every module sits in one architecture.

    ``scope`` limits the architecture to some top-level packages; modules of the
    other packages are unclassified in it. A model combined from ``parts``
    answers each module from the part whose scope contains it.
    """

    config: SmeltConfig
    modules: Mapping[str, ModuleInfo]
    packages: frozenset[str]
    features: Mapping[str, FeatureInfo] = field(default_factory=dict)
    scope: tuple[str, ...] | None = None
    parts: tuple[ArchitectureModel, ...] = ()

    @classmethod
    def build(
        cls,
        config: SmeltConfig,
        modules: Iterable[str],
        packages: Iterable[str],
        *,
        scope: Iterable[str] | None = None,
    ) -> ArchitectureModel:
        package_set = frozenset(packages)
        scoped = None if scope is None else tuple(scope)
        classifier = _Classifier(config, package_set, scoped)
        infos: dict[str, ModuleInfo] = {}
        features: dict[str, FeatureInfo] = {}
        for name in sorted(set(modules)):
            info = classifier.classify(name)
            infos[name] = info
            if info.feature is not None and info.feature not in features:
                package = classifier.feature_package(name)
                if package is not None:
                    features[info.feature] = FeatureInfo(info.feature, package)
        return cls(config, infos, package_set, dict(sorted(features.items())), scoped)

    @classmethod
    def combine(
        cls, config: SmeltConfig, parts: tuple[ArchitectureModel, ...]
    ) -> ArchitectureModel:
        """One view over several scoped architectures; the first part is the root."""
        modules: dict[str, ModuleInfo] = {}
        features: dict[str, FeatureInfo] = {}
        for part in parts:
            modules.update(
                (name, info) for name, info in part.modules.items() if part.owns(name)
            )
            for name, feature in part.features.items():
                features.setdefault(name, feature)
        return cls(
            config,
            dict(sorted(modules.items())),
            parts[0].packages,
            dict(sorted(features.items())),
            parts=parts,
        )

    @property
    def roots(self) -> list[str]:
        """The top-level packages this architecture governs."""
        if self.scope is None:
            return list(self.config.project.root_packages)
        return list(self.scope)

    def owns(self, module: str) -> bool:
        return self.scope is None or module.split(".", maxsplit=1)[0] in self.scope

    def part_for(self, module: str) -> ArchitectureModel:
        """The scoped architecture of ``module``; the model itself if not combined."""
        return next((part for part in self.parts if part.owns(module)), self)

    @property
    def layers(self) -> Mapping[str, LayerConfig]:
        return self.config.architecture.layers

    @property
    def has_features(self) -> bool:
        return self.config.architecture.features is not None

    def is_features_root(self, module: str) -> bool:
        """Whether ``module`` is the features root, which may re-export them."""
        features = self.part_for(module).config.architecture.features
        return features is not None and features.root == module

    def info(self, module: str) -> ModuleInfo | None:
        info = self.modules.get(module)
        if info is not None:
            return info
        if not self.is_first_party(module):
            return None
        if self.parts:
            part = self.part_for(module)
            return (
                part.info(module)
                if part is not self
                else ModuleInfo(module, ModuleKind.UNCLASSIFIED)
            )
        classifier = _Classifier(self.config, self.packages, self.scope)
        return classifier.classify(module)

    def planned_info(self, module: str, *, is_package: bool) -> ModuleInfo | None:
        """Classify a prospective source path with its implied package parents."""
        if not self.is_first_party(module):
            return None
        part = self.part_for(module)
        package = module if is_package else module.rpartition(".")[0]
        segments = package.split(".")
        parents = {".".join(segments[:end]) for end in range(1, len(segments) + 1)}
        classifier = _Classifier(part.config, part.packages | parents, part.scope)
        return classifier.classify(module)

    def is_first_party(self, module: str) -> bool:
        return any(
            is_within(module, root) for root in self.config.project.root_packages
        )

    def is_package(self, module: str) -> bool:
        return module in self.packages

    def layer_package(self, feature: str | None, layer: str) -> str | None:
        """The dotted package of ``layer`` inside ``feature`` (or the root package)."""
        path = self.layers[layer].path
        if path is None:
            return None
        if feature is not None:
            info = self.features.get(feature)
            if info is not None:
                return f"{info.package}.{path}"
            return self.feature_package_for(feature) + f".{path}"
        roots = self.roots
        return f"{roots[0]}.{path}" if roots else None

    def feature_package_for(self, feature: str) -> str:
        if feature in self.features:
            return self.features[feature].package
        spec = self.config.architecture.features
        if spec is not None and spec.root is not None:
            return f"{spec.root}.{feature}"
        if spec is not None and spec.pattern is not None:
            return spec.pattern.replace("{feature}", feature)
        return feature


class _Classifier:
    def __init__(
        self,
        config: SmeltConfig,
        packages: frozenset[str],
        scope: tuple[str, ...] | None = None,
    ) -> None:
        arch = config.architecture
        self._scope = scope
        self._roots = config.project.root_packages if scope is None else list(scope)
        self._shared = arch.shared
        self._composition_root = arch.composition_root
        self._wiring = arch.wiring
        self._central = {binding.prefix: binding for binding in arch.module_bindings()}
        self._packages = packages
        self._layer_paths = _layer_paths(arch)
        self._features = arch.features
        self._include_modules = (
            arch.features is not None and arch.features.include_modules
        )
        self._feature_prefix = _feature_prefix(arch.features)

    def classify(self, module: str) -> ModuleInfo:
        if (
            self._scope is not None
            and module.split(".", maxsplit=1)[0] not in self._scope
        ):
            return ModuleInfo(module, ModuleKind.UNCLASSIFIED)
        return self._classify_in_scope(module)

    def feature_package(self, module: str) -> str | None:
        match = self._match_feature(module)
        if match is None:
            return None
        return _feature_package(module, match[1])

    def _classify_in_scope(self, module: str) -> ModuleInfo:
        wiring = any(module_matches(pattern, module) for pattern in self._wiring)
        if any(is_within(module, root) for root in self._composition_root):
            return ModuleInfo(module, ModuleKind.COMPOSITION_ROOT, wiring=wiring)
        if any(is_within(module, shared) for shared in self._shared):
            return ModuleInfo(module, ModuleKind.SHARED, wiring=wiring)
        central = self._central_binding(module)
        match = self._match_feature(module)
        # A binding above the features keeps their layer; one inside a feature wins.
        if match is not None and (
            central is None
            or not is_within(central.prefix, _feature_package(module, match[1]))
        ):
            feature, rest = match
            binding = self._match_layer(module, rest) or central
            return ModuleInfo(
                module,
                ModuleKind.FEATURE,
                feature,
                layer=binding.layer if binding else None,
                wiring=wiring,
                layer_binding=binding,
            )
        if central is not None:
            return ModuleInfo(
                module,
                ModuleKind.FEATURE,
                layer=central.layer,
                wiring=wiring,
                central=True,
                layer_binding=central,
            )
        if self._features is None:
            binding = self._root_layer(module)
            kind = ModuleKind.FEATURE if binding else ModuleKind.UNCLASSIFIED
            return ModuleInfo(
                module,
                kind,
                layer=binding.layer if binding else None,
                wiring=wiring,
                layer_binding=binding,
            )
        return ModuleInfo(module, ModuleKind.UNCLASSIFIED, wiring=wiring)

    def _central_binding(self, module: str) -> LayerBinding | None:
        return next(
            (
                self._central[prefix]
                for prefix in module_prefixes(module)
                if prefix in self._central
            ),
            None,
        )

    def _root_layer(self, module: str) -> LayerBinding | None:
        """Without features, layers sit directly in a root package."""
        for root in self._roots:
            if module.startswith(f"{root}."):
                return self._match_layer(module, module[len(root) + 1 :].split("."))
        return None

    def _match_feature(self, module: str) -> tuple[str, list[str]] | None:
        prefix = self._feature_prefix
        if prefix is None:
            return None
        segments = module.split(".")
        index = len(prefix)
        if len(segments) <= index or segments[:index] != prefix:
            return None
        direct_module = self._include_modules and len(segments) == index + 1
        if ".".join(segments[: index + 1]) not in self._packages and not direct_module:
            return None
        return segments[index], segments[index + 1 :]

    def _match_layer(self, module: str, rest: list[str]) -> LayerBinding | None:
        for path, name in self._layer_paths:
            if rest[: len(path)] == path:
                suffix = ".".join(rest[len(path) :])
                prefix = module.removesuffix(f".{suffix}") if suffix else module
                return LayerBinding(prefix, name, f"layers.{name}.path")
        return None


def _feature_package(module: str, rest: list[str]) -> str:
    """The feature package of ``module``, whose segments below it are ``rest``."""
    segments = module.split(".")
    return ".".join(segments[: len(segments) - len(rest)])


def _layer_paths(arch: ArchitectureConfig) -> list[tuple[list[str], str]]:
    """Layer path segments and names, the most specific path first."""
    return sorted(
        (
            (layer.path.split("."), name)
            for name, layer in arch.layers.items()
            if layer.path is not None
        ),
        key=lambda item: -len(item[0]),
    )


def _feature_prefix(features: FeaturesConfig | None) -> list[str] | None:
    """The package segments above each feature, when features are declared."""
    if features is not None and features.root is not None:
        return features.root.split(".")
    if features is not None and features.pattern is not None:
        return features.pattern.split(".")[:-1]
    return None
