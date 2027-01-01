import re
from functools import cache

from smelt.config.errors import UPGRADE_GUIDE_URL, did_you_mean
from smelt.diagnostics.legacy_codes import (
    LEGACY_CODES,
    RENAMED_RULES,
    V2_NAMES,
)

from .packs import legacy_pack_codes

_V3_TARGETS = {
    "architecture/layer-boundary": "architecture/forbidden-layer-dependency",
    "architecture/forbidden-third-party-import": "architecture/forbidden-layer-dependency",
    "architecture/missing-required-module": "api/missing-required-module",
    "architecture/non-public-module-import": "api/forbidden-module-import",
    "architecture/forbidden-symbol-import": "api/forbidden-symbol-import",
    "architecture/missing-facade-export": "api/missing-facade-export",
    "imports/excess-package-imports": "api/excess-package-import-paths",
    "imports/prefer-package-import": "api/prefer-facade-import",
    "visibility/deep-package-reexport": "api/deep-reexport",
    "visibility/foreign-package-reexport": "api/foreign-reexport",
    "visibility/reexport-convention": "api/reexport-convention",
    "visibility/misplaced-dunder-all": "api/misplaced-dunder-all",
    "layout/reexport-only-module": "api/reexport-only-module",
    "visibility/internal-public-member": "visibility/prefer-private-symbol",
    "visibility/internal-public-module-symbol": "visibility/prefer-private-symbol",
    "visibility/internal-public-attribute": "visibility/prefer-private-symbol",
    "visibility/test-only-public-function": "visibility/prefer-private-symbol",
    "visibility/test-only-public-attribute": "visibility/prefer-private-symbol",
    "layout/forbidden-module-name": "layout/module-name-convention",
    "layout/forbidden-private-module": "layout/module-name-convention",
    "imports/forbidden-import-style": "layout/import-style-convention",
    "idioms/missing-interface-docstring": "layout/missing-interface-docstring",
    "complexity/excess-comprehension-loops": "complexity/excess-comprehension-steps",
    "imports/excess-module-imports": "complexity/excess-module-imports",
    "visibility/excess-private-definitions": "complexity/excess-private-definitions",
    "typing/anonymous-tuple-type": "modeling/anonymous-tuple-record",
    "typing/anonymous-dict-type": "modeling/anonymous-dict-return",
    "typing/prefer-deferred-annotations": "typing/prefer-unquoted-annotations",
    "typing/duplicate-enum-literal": "typing/literal-duplicates-enum",
    "typing/unstructured-kwargs": "typing/implicit-keyword-contract",
    "idioms/implicit-keyword-arguments": "typing/implicit-keyword-contract",
    "typing/implicit-optional-default": "idioms/fallback-on-falsy-value",
    "frameworks/fastapi-canon-contract-in-router": "fastapi-canon/contract-in-router",
    "frameworks/fastapi-canon-wire-model-in-router": "fastapi-canon/contract-in-router",
    "frameworks/fastapi-canon-error-in-router": "fastapi-canon/contract-in-router",
    "frameworks/forbidden-settings-default": "pydantic/forbidden-settings-default",
    "tests/duplicate-fixture-name": "tests/fixture-shadowing",
}

_RENAMED_RULES: dict[str, str] = {
    "complexity/constructor-logic": "complexity/excess-constructor-decisions",
    "complexity/complex-comprehension": "complexity/excess-comprehension-loops",
    "imports/package-import-fanout": "imports/excess-package-imports",
    "complexity/deep-object-navigation": "complexity/excess-attribute-depth",
    "complexity/nested-conditional-expression": "complexity/forbidden-nested-conditional",
    "modeling/stateful-dataclass": "modeling/dataclass-field-mutation",
    "layer-boundary": "architecture/layer-boundary",
    "cross-feature-import": "architecture/cross-feature-import",
    "third-party-denied": "architecture/forbidden-third-party-import",
    "import-cycle": "architecture/import-cycle",
    "shared-imports-feature": "architecture/shared-imports-feature",
    "composition-root-leak": "architecture/composition-root-leak",
    "private-module-import": "architecture/non-public-module-import",
    "package-import-fanout": "imports/excess-package-imports",
    "facade-export-gap": "architecture/missing-facade-export",
    "module-import-fanout": "imports/excess-module-imports",
    "unknown-layer": "architecture/unknown-layer",
    "forbidden-package-name": "layout/forbidden-module-name",
    "unclassified-module": "architecture/unclassified-module",
    "incomplete-coverage": "architecture/uncovered-source",
    "missing-required-module": "architecture/missing-required-module",
    "import-style": "imports/forbidden-import-style",
    "forbidden-module-docstring": "layout/module-docstring-convention",
    "forbidden-future-annotations": "typing/forbidden-future-annotations",
    "unnecessary-future-annotations": "typing/redundant-future-annotations",
    "no-private-modules": "layout/forbidden-private-module",
    "public-definitions-first": "layout/definition-order",
    "bundled-instance-assignment": "idioms/bundled-instance-assignment",
    "prefer-match-type-dispatch": "idioms/prefer-match-type-dispatch",
    "internal-public-member": "visibility/internal-public-member",
    "internal-static-helper": "layout/misplaced-static-helper",
    "redundant-str-enum-value": "modeling/redundant-str-enum-value",
    "prefer-package-import": "imports/prefer-package-import",
    "internal-public-module-symbol": "visibility/internal-public-module-symbol",
    "implicit-optional-default": "typing/implicit-optional-default",
    "deep-object-navigation": "complexity/excess-attribute-depth",
    "no-base-class-prefix": "modeling/forbidden-base-class-affix",
    "prefer-str-enum-discriminator": "modeling/prefer-str-enum-discriminator",
    "missing-module-docstring": "layout/module-docstring-convention",
    "no-base-class-suffix": "modeling/forbidden-base-class-affix",
    "secret-settings-field": "frameworks/prefer-secret-type",
    "redundant-dishka-provider": "frameworks/redundant-dishka-provider",
    "caller-before-callee": "layout/callee-before-caller",
    "package-only-dunder-all": "visibility/misplaced-dunder-all",
    "yaml-file-extension": "layout/file-name-convention",
    "compose-file-name": "layout/file-name-convention",
    "prefer-callable-instance": "idioms/prefer-callable-instance",
    "private-class-constant": "layout/misplaced-private-constant",
    "internal-public-attribute": "visibility/internal-public-attribute",
    "redundant-module-name": "layout/redundant-module-name",
    "deprecated-async-contextmanager-return": "typing/deprecated-async-contextmanager-return",
    "duplicate-literal-type": "typing/duplicate-literal-type",
    "private-symbol-import": "visibility/foreign-private-access",
    "await-in-call-argument": "complexity/inline-call-argument",
    "str-enum-auto-values": "modeling/str-enum-value-convention",
    "str-enum-explicit-values": "modeling/str-enum-value-convention",
    "redundant-private-delegate": "visibility/redundant-private-delegate",
    "redundant-name-alias": "idioms/redundant-name-alias",
    "excess-positional-parameters": "complexity/excess-positional-parameters",
    "prefer-deferred-annotations": "typing/prefer-deferred-annotations",
    "anonymous-tuple-type": "typing/anonymous-tuple-type",
    "missing-interface-docstring": "idioms/missing-interface-docstring",
    "stateful-dataclass": "modeling/dataclass-field-mutation",
    "missing-broad-except-reason": "idioms/missing-broad-except-reason",
    "missing-dataclass-option": "modeling/missing-dataclass-option",
    "duplicate-function": "complexity/duplicate-function",
    "prefer-project-base-class": "modeling/prefer-project-base-class",
    "prefer-domain-exception": "modeling/prefer-domain-exception",
    "duplicate-class-name": "modeling/duplicate-class-name",
    "duplicate-narrowing-assert": "idioms/duplicate-narrowing-assert",
    "missing-duration-unit": "modeling/implicit-duration-unit",
    "prefer-named-duration": "modeling/implicit-duration-unit",
    "nested-conditional-expression": "complexity/forbidden-nested-conditional",
    "mutable-field-in-frozen-dataclass": "modeling/mutable-field-in-frozen-dataclass",
    "parallel-record-fields": "modeling/parallel-record-fields",
    "loop-invariant-collection": "idioms/loop-invariant-collection",
    "complex-comprehension": "complexity/excess-comprehension-loops",
    "constructor-logic": "complexity/excess-constructor-decisions",
    "cross-module-private-attribute": "visibility/foreign-private-access",
    "comprehension-in-call-argument": "complexity/inline-call-argument",
    "excess-private-definitions": "visibility/excess-private-definitions",
    "test-location": "tests/misplaced-test",
    "private-test-access": "tests/private-access",
    "forbidden-test-mock": "tests/forbidden-mock",
    "string-patch-target": "tests/string-patch-target",
    "excessive-test-patches": "tests/excess-patches",
    "test-without-outcome-check": "tests/missing-outcome-check",
    "test-only-checks-possibly-empty-data": "tests/vacuous-assertion",
    "unbounded-test-wait": "tests/unbounded-wait",
    "independent-test-case-loop": "tests/independent-case-loop",
    "async-mock-without-await-check": "tests/missing-await-assertion",
    "test-only-public-function": "visibility/test-only-public-function",
    "test-only-public-attribute": "visibility/test-only-public-attribute",
    "nondeterministic-test-data": "tests/nondeterministic-data",
    "unused-suppression": "meta/unused-suppression",
    "suppression-without-reason": "meta/missing-suppression-reason",
    "resolved-debt": "meta/resolved-debt",
}

_CURRENT_RENAMES = {
    "modeling/forbidden-base-class-affix": "modeling/forbidden-class-affix",
}

_REMOVED_PACK_REASON = "Smelt no longer ships the FastAPI and FastAPI Canon packs"

_INFORMATION_HIDING = "information-hiding"
_INFORMATION_HIDING_TARGET = "visibility/prefer-private-symbol"

_REMOVED_RULES = {
    "complexity/duplicate-parameter-group": (
        "matching parameter names do not establish a shared record"
    ),
    "complexity/repeated-numeric-factor": (
        "equal factors can represent unrelated units or calculations"
    ),
    "meta/resolved-debt": "persistent debt baselines were removed",
    "docs/excess-paragraph-words": ("splitting a paragraph does not shorten the text"),
    "fastapi/missing-route-contract": _REMOVED_PACK_REASON,
    "fastapi/redundant-router-name": _REMOVED_PACK_REASON,
    "fastapi-canon/contract-in-router": _REMOVED_PACK_REASON,
    "fastapi-canon/prefer-empty-response": _REMOVED_PACK_REASON,
    "fastapi-canon/redundant-channel-name": _REMOVED_PACK_REASON,
    "fastapi-canon/redundant-server-name": _REMOVED_PACK_REASON,
    "idioms/missing-broad-except-reason": (
        "a comment does not make a swallowed error visible"
    ),
    "idioms/prefer-callable-instance": (
        "a single public method does not show that a class should be callable"
    ),
    "layout/missing-interface-docstring": (
        "a required docstring often only repeats the signature"
    ),
    "pydantic/forbidden-settings-default": ("defaults in settings classes are fine"),
    "tests/missing-mirror-test": (
        "a test file at the mirrored path does not show that the module is tested"
    ),
}

_MERGED_CODES: dict[str, str] = {
    "SMT325": "LAY002",
    "SMT326": "MOD002",
    "SMT332": "LAY007",
    "SMT342": "MOD004",
    "SMT358": "MOD010",
    "SMT365": "VIS005",
    "SMT366": "CPX002",
}


_SPLIT_FAMILY = "frameworks"

_SPLIT_RULES = {
    "complexity/inline-call-argument": (
        "complexity/inline-aggregate-argument",
        "complexity/inline-await-argument",
        "complexity/inline-comprehension-argument",
        "complexity/inline-conditional-argument",
    ),
}


def migration_catalog() -> dict[str, str | tuple[str, ...]]:
    catalog: dict[str, str | tuple[str, ...]] = {}
    for key in sorted(_retired_selectors()):
        if targets := replacement_selectors(key):
            catalog[key] = targets[0] if len(targets) == 1 else targets
    return catalog


def removal_catalog() -> dict[str, str]:
    return {
        key: _REMOVED_RULES[name]
        for key in sorted(_retired_selectors())
        if (name := _removed_rule(key))
    }


def _retired_selectors() -> set[str]:
    return {
        *V2_NAMES,
        *LEGACY_CODES,
        *_MERGED_CODES,
        *_RENAMED_RULES,
        *_CURRENT_RENAMES,
        *_V3_TARGETS,
        *RENAMED_RULES,
        *_SPLIT_RULES,
        *_REMOVED_RULES,
        _INFORMATION_HIDING,
    }


def removal_reason(key: str) -> str | None:
    name = _removed_rule(key)
    return _REMOVED_RULES[name] if name else None


def selector_hint(selector: str, known: list[str]) -> str:
    return retired_hint(selector, {}) or did_you_mean(selector, known)


def retired_hint(key: str, codes: dict[str, str]) -> str:
    if key not in codes and key in _pack_selectors():
        family = key.partition("/")[0]
        return f"; load package:smelt-cli/{family} in extensions and run smelt extensions sync"
    return _legacy_hint(key)


@cache
def _pack_selectors() -> frozenset[str]:
    selectors: set[str] = set()
    for code in legacy_pack_codes():
        selectors.update((code.partition("/")[0], code))
    return frozenset(selectors)


def _legacy_hint(key: str) -> str:
    if removal := _removal_hint(key):
        return removal
    if replacements := replacement_selectors(key):
        if len(replacements) > 1:
            return (
                f"; split into {', '.join(replacements)}. Run `smelt config migrate` "
                f"(see {UPGRADE_GUIDE_URL})"
            )
        return f'; renamed to "{replacements[0]}"; run `smelt config migrate` (see {UPGRADE_GUIDE_URL})'
    if key.lower().removesuffix("/") == _SPLIT_FAMILY:
        return "; use dishka or pydantic for the remaining frameworks rules"
    if key.lower().removesuffix("/") == "imports" or re.fullmatch(
        r"[A-Z]{3}\d*", key.upper()
    ):
        return (
            "; code prefixes and the imports family were removed. Use full rule names"
        )
    return ""


def replacement_selectors(key: str) -> tuple[str, ...]:
    if key.lower() == _INFORMATION_HIDING:
        return (_INFORMATION_HIDING_TARGET,)
    target = _v3_rule_name(_v2_rule_name(key))
    if target in _SPLIT_RULES:
        return _SPLIT_RULES[target]
    return (target,) if target not in (key, _removed_rule(key)) else ()


def _removed_rule(key: str) -> str | None:
    name = _v3_rule_name(_v2_rule_name(key))
    return name if name in _REMOVED_RULES else None


def _removal_hint(key: str) -> str:
    reason = removal_reason(key)
    if reason is None:
        return ""
    return (
        f"; removed because {reason}. Run `smelt config migrate --write` to delete the "
        "selector, or `smelt style sync` for a copy of the House Style "
        f"(see {UPGRADE_GUIDE_URL})"
    )


def _v2_rule_name(key: str) -> str:
    wanted = key.strip().upper()
    code = _MERGED_CODES.get(wanted) or LEGACY_CODES.get(wanted, wanted)
    previous = V2_NAMES.get(code) or _RENAMED_RULES.get(key) or key
    return _CURRENT_RENAMES.get(previous, previous)


def _v3_rule_name(name: str) -> str:
    target = _V3_TARGETS.get(name, name)
    return RENAMED_RULES.get(target, target)
