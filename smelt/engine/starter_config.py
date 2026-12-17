"""Render the starter smelt.yml that init writes from an inferred policy."""

from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.config.patterns import module_prefixes
from smelt.diagnostics.violation import Category
from smelt.engine.mirror_inference import DEFAULT_MIRROR
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    from smelt.engine.inferred_config import InferredConfig

LOCAL_SCHEMA = ".smelt.schema.json"


def render_config(
    inferred: InferredConfig,
    *,
    maintainability: bool = False,
    schema: str = LOCAL_SCHEMA,
) -> str:
    """Render the starter config; ``schema`` is the editor schema its modeline names."""
    out = [
        modeline(schema),
        "# Python guardrails for smelt. Reference: `smelt config schema`,",
        "# rule details: `smelt explain <rule>`.",
        "version: 4",
    ]
    out.extend(
        [
            "",
            "project:",
            f"  source_roots: {_list(inferred.source_roots)}",
            f"  # root_packages: {_list(inferred.root_packages)}  # discovered from source_roots",
            f"  test_roots: {_list(inferred.test_roots)}",
            "  # exclude:",
            '  #   "**/migrations/**": Generated database migrations.',
        ]
    )
    out.extend(
        f"  # not analyzed: workspace member {member.path} ({member.skipped})"
        for member in inferred.members
        if member.skipped
    )
    if not maintainability or inferred.layers:
        out.extend(["", "architecture:"])
        out.extend(_architecture(inferred))
    out.extend(
        [
            "",
            "# Optional naming convention:",
            "# style:",
            "#   forbidden_names: [utils, helpers]",
            "",
            "tests:",
            f"  layout: {inferred.mirror.draft_layout if inferred.mirror else 'none'}",
        ]
    )
    if inferred.mirror is not None and inferred.mirror.pattern != DEFAULT_MIRROR:
        out.append(f'  mirror: "{inferred.mirror.pattern}"')
    if inferred.mirror is not None:
        guess = inferred.mirror
        out.append(
            f"  # {guess.mirrored} of {guess.total} test files match this mirror pattern; review before enforcing it."
        )
    rules = maintainability_rules() if maintainability else _rules_block()
    out.extend(["", *rules])
    out.extend(
        [
            "",
            "# Adopt incrementally: `smelt debt` records today's findings.",
            "# debt: .smelt/debt.json",
        ]
    )
    return "\n".join(out) + "\n"


def modeline(schema: str = LOCAL_SCHEMA) -> str:
    """The comment that associates a config with its editor schema."""
    return f"# yaml-language-server: $schema={schema}"


def maintainability_rules() -> list[str]:
    """Render a fixed list of named starter choices using current catalog metadata."""
    catalog = build_rule_set(lazy=True).rules
    lines = [
        "# Declared policies already run. Review these additional checks before enabling them.",
        "rules:",
    ]
    for family in Category:
        family_lines = []
        for rule in catalog:
            if rule.category is not family:
                continue
            severity = rule.default_severity
            if rule.name in _STARTER_RULES:
                family_lines.append(f"  {rule.name}: {severity.value}")
            elif getattr(rule, "activation", None) is None and not getattr(
                rule, "enabled_by_default", False
            ):
                family_lines.append(f"  # {rule.name}: {severity.value}")
        if family_lines:
            lines.extend([f"  # {family.value}", *family_lines])
    return lines


_STARTER_RULES = {
    "complexity/unused-definition",
    "layout/definition-order",
    "idioms/bundled-instance-assignment",
    "visibility/prefer-private-symbol",
    "tests/missing-outcome-check",
    "tests/vacuous-assertion",
    "tests/unbounded-wait",
    "tests/missing-await-assertion",
}


def _rules_block() -> list[str]:
    return [
        "# Declared policies already run. Add checks or change severities here.",
        "# rules:",
        "#   architecture/import-cycle: error",
        "#   architecture/unclassified-module: warning",
    ]


def _architecture(inferred: InferredConfig) -> list[str]:
    out: list[str] = []
    if inferred.features_root is not None:
        out.append("  features:")
        out.append(
            f"    root: {inferred.features_root}  # every direct child package is a feature"
        )
    elif inferred.features_pattern is not None:
        out.append("  features:")
        out.append(f'    pattern: "{inferred.features_pattern}"')
    else:
        out.append("  # features:")
        out.append(
            "  #   root: myapp.features  # every direct child package is a feature"
        )
    if inferred.shared:
        out.append(
            f"  shared: {_list(inferred.shared)}  # importable everywhere; must not import features"
        )
    else:
        out.append("  # shared: [myapp.shared]")
    out.extend(_composition_lines(inferred))
    out.extend(_wiring_lines(inferred.wiring, inferred.evidence))
    out.extend(
        f"  # Assign {package} to the modules list of its intended layer."
        for package in inferred.unclassified_roots
    )
    out.append("")
    placement = "feature_path" if inferred.has_features else "root_path"
    if inferred.layers:
        out.extend(["  default_third_party: allow", "  layers:"])
        for layer in inferred.layers:
            out.extend(
                [
                    f"    {layer.name}:",
                    f"      {placement}: {layer.path}",
                    f"      may_depend_on: {_list(layer.may_depend_on)}",
                ]
            )
            modules = _layer_modules(inferred.modules, layer.name)
            if modules:
                out.append(f"      modules: {_list(modules)}")
            if layer.name in ("domain", "application"):
                out.append(
                    "      # For a framework-free core: third_party: {default: deny, allow: [pydantic]}"
                )
    else:
        out.extend(
            [
                "  # layers:",
                "  #   domain:",
                f"  #     {placement}: domain",
                "  #     may_depend_on: []",
                "  #   application:",
                f"  #     {placement}: application",
                "  #     may_depend_on: [domain]",
            ]
        )
    if inferred.has_features:
        out.extend(["  cross_feature:", "    default: deny", *_allow_lines(inferred)])
    out.extend(
        [
            "  import_graph:",
            "    transitive: false  # direct imports only; true checks all reachable architectural and third-party dependencies",
            "    type_checking: include",
        ]
    )
    return out


def _allow_lines(inferred: InferredConfig) -> list[str]:
    """No blanket layer pair: each feature relationship is declared on purpose."""
    layer = next(
        (
            name
            for name in ("application", "domain")
            if any(inferred_layer.name == name for inferred_layer in inferred.layers)
        ),
        inferred.layers[0].name if inferred.layers else None,
    )
    names = inferred.features or ["orders", "billing"]
    if layer is None or len(names) < 2:  # noqa: PLR2004 -- The example edge requires two distinct features.
        return ["    allow: {}"]
    return [
        "    allow: {}  # declare each feature relationship explicitly, e.g.:",
        f"    #   {names[1]}.{layer}: [{names[0]}.{layer}]",
    ]


def _composition_lines(inferred: InferredConfig) -> list[str]:
    roots = inferred.composition_root
    explained = any(root in inferred.evidence for root in roots)
    if not explained and not inferred.candidates:
        if roots:
            return [f"  composition_root: {_list(roots)}"]
        return ["  # composition_root: [myapp.bootstrap]"]
    out = ["  composition_root:"]
    for root in roots:
        if root in inferred.evidence:
            out.append(f"    # {inferred.evidence[root]}")
        out.append(f"    - {root}")
    for candidate in inferred.candidates:
        out.extend(
            [
                f"    # Candidate ({candidate.confidence} confidence, {candidate.reason}):",
                f"    # {' → '.join(candidate.chain)}",
                f"    # - {candidate.module}",
            ]
        )
    return out


def _wiring_lines(modules: list[str], evidence: dict[str, str]) -> list[str]:
    if not modules:
        return []
    out = ["  wiring:  # provider modules; they keep their feature and layer"]
    for module in modules:
        if module in evidence:
            out.append(f"    # assembles providers: {evidence[module]}")
        out.append(f"    - {module}")
    return out


def _layer_modules(bindings: dict[str, str], layer: str) -> list[str]:
    modules: list[str] = []
    for module, assigned in bindings.items():
        if assigned != layer:
            continue
        parents = module_prefixes(module.rpartition(".")[0])
        inherited = next(
            (bindings[parent] for parent in parents if parent in bindings), None
        )
        if inherited != assigned:
            modules.append(module)
    return modules


def _list(values: list[str]) -> str:
    return "[" + ", ".join(values) + "]"
