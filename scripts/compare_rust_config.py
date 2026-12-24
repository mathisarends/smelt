"""Compare the Rust config loader with the Python loader, case by case.

Each case is a config file in a small temporary project: valid policies, every key
replaced by values of the wrong type, removed and unknown keys, YAML scalars and
YAML structures. Both loaders must produce the same policy or the same error.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from smelt.config.errors import ConfigError
from smelt.config.loader import load_config
from smelt.config.models import RuleOverride

if TYPE_CHECKING:
    from collections.abc import Iterator

_WRONG_VALUES: tuple[Any, ...] = (
    None,
    True,
    False,
    0,
    1,
    -1,
    2,
    3,
    1.5,
    "",
    " ",
    "x",
    "a.b",
    "allow",
    "2",
    "yes",
    [],
    ["x"],
    [1],
    [None],
    {},
    {"x": 1},
    {"value": 1},
    {"reason": "r"},
    {"value": "x", "reason": "r"},
    {1: "x"},
)
_UNKNOWN_KEYS = (
    "unknown_key",
    "structure",
    "modules",
    "imports",
    "contracts",
    "coverage",
    "enabled",
    "preset",
    "export_at",
    "max_module_imports",
    "member_visibility",
)
_SCALARS = (
    "yes",
    "no",
    "on",
    "off",
    "y",
    "n",
    "true",
    "True",
    "TRUE",
    "false",
    "null",
    "Null",
    "~",
    "0",
    "007",
    "0o7",
    "0x1F",
    "0b101",
    "1_000",
    "+1",
    "-1",
    "1.5",
    "1.",
    ".5",
    "-.5",
    "1e3",
    "1.0e+3",
    "1_0.5",
    ".inf",
    "-.INF",
    ".nan",
    "12:30",
    "12:30:15",
    "1:20.5",
    "2020-01-01",
    "2020-1-1 10:00:00",
    '"quoted"',
    "'single'",
    "'it''s'",
    '"tab\\there"',
    "!!str 1",
    "!!int '2'",
    "!!bool 'yes'",
    "!!float 1",
    "!!null ''",
    "!!python/name:os.system",
    "[1, 2]",
    "{a: 1}",
    "|\n    text",
    ">\n    folded",
)
_STRUCTURES = (
    "",
    "# only a comment\n",
    "---\n",
    "---\nversion: 2\n---\nversion: 2\n",
    "- a\n- b\n",
    "plain\n",
    "version: 3\nversion: 2\n",
    "version: 3\nproject: &p {root_packages: [app]}\nstyle: *p\n",
    "base: &b {root_packages: [app]}\nversion: 2\nproject:\n  <<: *b\n",
    "version: 3\nproject:\n  <<: {root_packages: [app]}\n  root_packages: [other]\n",
    "version: 3\nproject:\n  <<: [{root_packages: [app]}, {source_roots: [.]}]\n",
    "version: 3\nproject:\n  <<: 1\n",
    "version: 3\nproject: &p\n  self: *p\n",
    "version: 3\nproject: {root_packages: [app]}\nrules: &r [*r]\n",
    "version: 3\nproject: *missing\n",
    "version: 3\nproject: {root_packages: [app]\n",
    "version: 3\n  project: {}\n",
    "? [a]\n: 1\n",
    "1: a\n1.0: b\n",
    "true: a\n1: b\n",
    "version: 3\nproject: {root_packages: [app]}\n1: x\n",
    "version: 3\nproject: {root_packages: [app]}\n-1: x\n",
    "version: 3\nproject: {root_packages: [app]}\nrules: {1: off}\n",
    "version: 3\nproject: {root_packages: [app]}\nrules: {null: off}\n",
    "\ufeffversion: 2\nproject: {root_packages: [app]}\n",
    "version: 3\r\nproject: {root_packages: [app]}\r\n",
    "version: 1\n",
    "version: 3.0\nproject: {root_packages: [app]}\n",
    "version: '2'\nproject: {root_packages: [app]}\n",
    "version: true\nproject: {root_packages: [app]}\n",
)
_SINGLE: dict[str, Any] = {
    "version": 3,
    "project": {
        "root_packages": ["app"],
        "source_roots": ["."],
        "test_roots": ["tests"],
        "exclude": ["app/generated", {"path": "app/vendor", "reason": "vendored"}],
        "python_version": "3.12",
    },
    "architecture": {
        "features": {"root": "app.features"},
        "shared": ["app.shared"],
        "composition_root": ["app.main"],
        "wiring": ["app.*.wiring"],
        "layers": {
            "domain": {
                "path": "domain",
                "third_party": {"default": "deny", "allow": ["pydantic"]},
            },
            "application": {"path": "application", "may_depend_on": ["domain"]},
            "infrastructure": {
                "modules": ["app.infra"],
                "may_depend_on": ["application", "domain"],
                "third_party": "allow",
            },
        },
        "cross_feature": {
            "default": "deny",
            "allow": [
                "application -> domain",
                {"from": "a.application", "to": "b.domain"},
            ],
        },
        "import_graph": {
            "type_checking": "ignore",
            "transitive": True,
            "cycles": ["features", "modules"],
            "type_checking_cycles": "ignore",
        },
        "packages": {
            "api": {
                "match": "app.features.*",
                "required": ["service"],
                "public": ["service", "."],
                "min_imports_to_bundle": 2,
                "min_importers_to_export": 2,
                "count_tests": True,
                "test_access": "mirrored",
            }
        },
        "canonical_exports": {"app.shared.errors.Base": "app.shared.Base"},
    },
    "style": {
        "imports": {"style": "absolute", "max_relative_level": 2},
        "reexports": {"value": "alias", "reason": "legacy packages"},
        "module_import_exemptions": ["facades"],
        "module_docstrings": "allow",
        "discriminator_name": "kind",
        "module_logger_name": "logger",
        "comments": "allow",
        "docstrings": "interfaces",
        "docstring_readers": ["harnessed.tool", "pydantic.BaseModel"],
        "attribute_docstring_readers": ["app.shared.Model"],
        "future_annotations": "forbid",
        "private_modules": "allow",
        "public_attribute_boundary": "module",
        "private_attribute_boundary": "package",
        "ordering": {"constants_exempt": True, "constants_first": True, "fix": "off"},
        "type_dispatch": {"style": "match", "min_branches": 4},
        "navigation": {"namespace_types": ["a.b.C"], "instance_factories": ["a.b.f"]},
        "str_enum_values": "auto",
        "dataclass_options": ["frozen"],
        "bases": {"pydantic.BaseModel": "app.shared.Model"},
        "third_party_reexports": ["fastapi"],
        "errors": {"base": "app.shared.Error", "allow": ["ValueError"]},
        "forbidden_names": ["utils"],
        "file_naming": {"yaml_extension": "yml", "compose_basename": "compose"},
    },
    "overrides": {
        "api": {
            "match": "app.features.*",
            "style": {"reexports": "all"},
            "rules": {
                "complexity/excess-positional-parameters": {
                    "max": 3,
                    "reason": "small interface",
                }
            },
        }
    },
    "tests": {
        "layout": "mirror",
        "mirror": "{path}/test_{module}.py",
        "mirror_exclude": ["app/main.py"],
        "mirror_suffixes": True,
        "quality_exclude": ["tests/legacy/**"],
        "forbidden_mock_paths": ["tests/domain/**"],
        "assertion_helpers": ["tests.helpers.check"],
        "timeout_helpers": ["tests.helpers.wait"],
    },
    "rules": {
        "complexity/excess-positional-parameters": {"severity": "warning", "max": 4},
        "complexity/excess-module-imports": {"max": 10, "reason": "large facade"},
        "layout/excess-module-name-parts": {"severity": "hint", "max": 2},
        "layout/duplicate-module-prefix": "hint",
        "architecture/uncovered-source": "error",
        "modeling": "off",
        "modeling/anonymous-dict-return": {"min_keys": 4},
        "tests/inline-cleanup": {"repeated_cleanup": {"min_tests": 2}},
        "tests/missing-skip-reason": {"reason_pattern": "#[0-9]+"},
        "tests/duplicate-test-double": {"min_modules": 2},
        "tests/unbounded-wait": {"polling_loops": True},
        "tests/parameter-dependent-branch": {"expected_values": True},
        "tests/missing-case-id": {"max_string_length": 100},
        "tests/independent-case-loop": {"exception_loops": True},
    },
    "ignore": [
        {
            "rule": "complexity/excess-positional-parameters",
            "modules": ["app.legacy"],
            "paths": ["app/old.py"],
            "reason": "scheduled for removal",
        }
    ],
    "debt": ".smelt/debt.json",
}
_DORMANT_BASE: dict[str, Any] = {
    "rules": {
        "api/missing-facade-export": "error",
        "modeling/prefer-domain-exception": {"severity": "error", "reason": "shared"},
        "typing/redundant-future-annotations": "error",
    }
}
_DORMANT_PROJECTS: dict[str, dict[str, Any]] = {
    "without a policy": {},
    "with a style policy": {"style": {"errors": {"base": "app.E"}}},
    "with a policy in one package": {
        "overrides": {"app": {"style": {"errors": {"base": "app.E"}}}}
    },
    "with an own entry": {"rules": {"modeling/prefer-domain-exception": "error"}},
    "with an own parameter": {
        "rules": {"modeling/prefer-domain-exception": {"severity": "hint"}}
    },
    "turned off": {"rules": {"modeling/prefer-domain-exception": "off"}},
    "with a capped family": {"rules": {"modeling": "hint", "typing": "off"}},
    "with an opposing policy": {"style": {"future_annotations": "forbid"}},
    "with an entry in one package": {
        "overrides": {"app": {"rules": {"modeling/prefer-domain-exception": "error"}}}
    },
}
_LISTS_BASE: dict[str, Any] = {
    "architecture": {"import_graph": {"cycles": ["modules"]}},
    "docs": {"markdown": ["README.md"]},
    "ignore": [{"rule": "docs", "paths": ["a.md"], "reason": "shared"}],
    "style": {
        "dataclass_options": ["frozen"],
        "forbidden_class_affixes": {"value": ["Base", "Impl"], "reason": "shared"},
        "forbidden_names": ["utils", "helpers"],
        "reasons": {"dataclass_options": "shared"},
    },
}
_LISTS_PROJECT: dict[str, Any] = {
    "version": 4,
    "extends": ["lists.yml"],
    "project": {"root_packages": ["app"]},
    "architecture": {"import_graph": {"cycles": {"extend": ["layers", "modules"]}}},
    "docs": {"markdown": {"extend": ["docs/*.md"]}},
    "style": {
        "dataclass_options": {"extend": ["slots"]},
        "forbidden_class_affixes": {"extend": ["Api", "Base"], "reason": "own"},
        "forbidden_names": {"extend": ["helpers", "manager", "manager"]},
    },
}
_LISTS_EXTENSIONS: dict[str, dict[str, Any]] = {
    "an inherited reason": {
        "style": {"forbidden_class_affixes": {"extend": ["Api"]}},
    },
    "a separate reason": {
        "style": {
            "dataclass_options": {"extend": ["slots"]},
            "forbidden_class_affixes": {"extend": ["Api"]},
            "reasons": {"dataclass_options": "own", "forbidden_class_affixes": "own"},
        }
    },
    "two separate reasons": {
        "style": {
            "dataclass_options": {"extend": ["slots"], "reason": "own"},
            "reasons": {"dataclass_options": "own"},
        }
    },
    "nothing new": {"style": {"forbidden_names": {"extend": ["utils"]}}},
    "no inherited list": {
        "tests": {"forbidden_mock_paths": {"extend": ["tests/**"]}},
        "style": {"third_party_reexports": {"extend": ["fastapi"]}},
    },
    "a value": {"style": {"dataclass_options": {"extend": ["slots"], "value": []}}},
    "an exception": {"ignore": {"extend": [{"rule": "docs", "paths": ["b.md"]}]}},
    "a package override": {
        "overrides": [
            {"match": "app", "style": {"dataclass_options": {"extend": ["slots"]}}}
        ]
    },
    "a feature named extend": {
        "architecture": {"cross_feature": {"allow": {"extend": ["billing"]}}}
    },
}
_WORKSPACE_ROOT: dict[str, Any] = {
    "version": 3,
    "project": {"workspace": "uv"},
    "architecture": {
        "members": {"packages/a": {"may_depend_on": ["packages/b"]}},
    },
    "style": {"reexports": "all", "module_docstrings": "allow"},
    "rules": {"complexity/excess-positional-parameters": "warning"},
}
_WORKSPACE_MEMBER: dict[str, Any] = {
    "version": 3,
    "project": {"exclude": ["generated", {"path": "vendor", "reason": "vendored"}]},
    "style": {
        "module_docstrings": {"value": "require", "reason": "public library"},
    },
    "overrides": {
        "inner": {
            "match": "a.core",
            "style": {
                "reexports": {"value": "alias", "reason": "legacy"},
                "attribute_docstring_readers": {"value": [], "reason": "unpublished"},
            },
            "rules": {"complexity/excess-positional-parameters": {"max": 2}},
        }
    },
    "rules": {
        "complexity/forbidden-nested-conditional": "error",
        "complexity/excess-positional-parameters": {"max": 3, "reason": "small api"},
    },
    "ignore": [
        {
            "rule": "complexity/forbidden-nested-conditional",
            "paths": ["src/a/old.py"],
            "reason": "legacy",
        }
    ],
    "architecture": {
        "layers": {
            "domain": {"modules": ["a.domain"]},
            "app": {"modules": ["a.app"], "may_depend_on": ["domain"]},
        },
        "packages": {"inner": {"match": "a.core", "public": ["."]}},
    },
    "debt": "debt.json",
}
_WORKSPACE_PYPROJECT = """\
[project]
name = "root"
version = "0"

[tool.uv.workspace]
members = ["packages/*"]
exclude = ["packages/skipped"]
"""
_MEMBER_PACKAGES = (
    "app/__init__.py",
    "packages/a/src/a/__init__.py",
    "packages/a/src/a/core/__init__.py",
    "packages/b/b/__init__.py",
    "packages/skipped/s/__init__.py",
    "tests/test_root.py",
    "packages/a/tests/test_a.py",
)
_PYTHON_LABELS = re.compile(
    r"\.(?:literal\[[^\]]*\]|function-after\[[^\]]*\]|RuleOverride|SourceExclusion"
    r"|CrossFeatureAllowance|str(?=:))"
)


@dataclass(frozen=True, slots=True)
class Case:
    label: str
    file: str
    text: str


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="*", type=Path)
    parser.add_argument("--cases", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=20261123)
    parser.add_argument("--show", type=int, default=12)
    parser.add_argument(
        "--native",
        type=Path,
        default=Path(sys.executable).with_name(
            "smelt.exe" if os.name == "nt" else "smelt"
        ),
    )
    args = parser.parse_args()
    native = args.native.resolve()
    tally = _Tally(limit=args.show)
    with tempfile.TemporaryDirectory(prefix="smelt-config-parity-") as temporary:
        root = Path(temporary).resolve()
        single = _project(root / "single", {"app/__init__.py": ""})
        for case in _single_cases(random.Random(args.seed), args.cases):  # noqa: S311
            tally.compare(single, case, native)
        workspace = _project(
            root / "workspace",
            {
                **dict.fromkeys(_MEMBER_PACKAGES, ""),
                "pyproject.toml": _WORKSPACE_PYPROJECT,
                "smelt.yml": _dump(_WORKSPACE_ROOT),
                "packages/a/smelt.yml": _dump(_WORKSPACE_MEMBER),
            },
        )
        for case in _workspace_cases(
            random.Random(args.seed + 1),  # noqa: S311
            args.cases,
        ):
            tally.compare(workspace, case, native)
        composed = _project(
            root / "composed",
            {
                "app/__init__.py": "",
                "base.yml": _dump(_SINGLE),
                "dormant.yml": _dump(_DORMANT_BASE),
                "lists.yml": _dump(_LISTS_BASE),
            },
        )
        for case in _composed_cases(
            random.Random(args.seed + 2),  # noqa: S311
            args.cases // 3,
        ):
            tally.compare(composed, case, native)
    for project in args.projects:
        path = project.resolve() / "smelt.yml"
        tally.compare(
            project.resolve(),
            Case(f"project {project.name}", "smelt.yml", path.read_text("utf-8")),
            native,
            restore=False,
        )
    _emit(tally.summary())
    return 1 if tally.different else 0


def _emit(line: str) -> None:
    sys.stdout.write(f"{line}\n")


def _dump(document: Any) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def _project(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _paths(value: Any, prefix: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield (*prefix, key)
            yield from _paths(child, (*prefix, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield (*prefix, index)
            yield from _paths(child, (*prefix, index))


def _parent(document: Any, path: tuple[Any, ...]) -> Any:
    for key in path[:-1]:
        document = document[key]
    return document


def _mutations(document: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    paths = list(_paths(document))
    for path in paths:
        shown = ".".join(str(part) for part in path)
        for value in _WRONG_VALUES:
            changed = copy.deepcopy(document)
            _parent(changed, path)[path[-1]] = copy.deepcopy(value)
            yield f"{shown} = {value!r}", changed
        changed = copy.deepcopy(document)
        del _parent(changed, path)[path[-1]]
        yield f"without {shown}", changed
    for path in [(), *paths]:
        target: Any = document
        for key in path:
            target = target[key]
        if not isinstance(target, dict):
            continue
        shown = ".".join(str(part) for part in path) or "<root>"
        for key in _UNKNOWN_KEYS:
            changed = copy.deepcopy(document)
            parent = changed
            for step in path:
                parent = parent[step]
            parent[key] = 1
            yield f"{shown} + {key}", changed


def _sampled(
    cases: Iterator[Case], generator: random.Random, limit: int
) -> Iterator[Case]:
    all_cases = list(cases)
    if len(all_cases) > limit:
        all_cases = generator.sample(all_cases, limit)
    yield from all_cases


def _format_cases() -> Iterator[Case]:
    project = "version: 4\nproject: {root_packages: [app], exclude: {'build/**': Generated.}}\n"
    yield Case(
        "v4 policy",
        "smelt.yml",
        project
        + """\
docs:
  markdown: [README.md, "docs/**/*.md"]
  budgets:
    README.md: 0
    "**/SKILL.md": 500
rules:
  docs/excess-paragraph-words: {max: 75}
  docs/missing-document-budget: warning
architecture:
  features: {root: app.features}
  layer_root: app
  default_third_party: deny
  layers:
    core: {may_depend_on: []}
    domain: {feature_path: domain, third_party: {allow: [pydantic]}}
    api:
      feature_path: presentation
      modules: [app.platform]
      may_depend_on: [domain]
      third_party: {default: allow, deny: [sqlalchemy]}
  cross_feature:
    allow: {orders.api: [billing.domain, catalog.domain]}
  optional_imports:
    default_entries: [app]
    extras:
      skills: {imports: [yaml], add_entries: [app.skills]}
      tests: {imports: [pytest], entries: [app.testing]}
  packages:
    - match: [app.core, app.platform]
      required: [models]
    - match: app.core
      public: ['.']
overrides:
  - match: [app.core, app.platform]
    style: {reexports: all, future_annotations: when-needed}
    rules: {layout/definition-order: error}
  - match: app.platform
    style: {reexports: alias}
    rules: {layout/definition-order: warning}
""",
    )
    for budgets in (
        '{"a.md": -1}',
        '{"a.md": true}',
        '{"a.md": 1.5}',
        '{"a.md": "20"}',
        '{"../a.md": 2}',
        '{"a.md": 3, "./a.md": 2}',
        '{"docs/": 100}',
        '{"docs/[ab].md": 100}',
        '{"docs/{a,b}.md": 100}',
    ):
        yield Case(
            f"document budgets {budgets}",
            "smelt.yml",
            project + f"docs:\n  budgets: {budgets}\n",
        )
    for fields in (
        "layers: {core: {root_path: core}}",
        "layers: {core: {feature_path: core}}",
        "layers: {core: {path: core}}",
        "default_third_party: none",
        "layer_root: app/invalid",
        "cross_feature: {allow: {a.api: []}}",
        "packages: [{match: []}]",
        "optional_import_entries: [app]",
        "optional_imports: {extras: {x: {entries: [app], add_entries: [app.cli]}}}",
    ):
        yield Case(
            f"v4 {fields}", "smelt.yml", project + "architecture:\n  " + fields + "\n"
        )


def _single_cases(generator: random.Random, limit: int) -> Iterator[Case]:
    yield from _format_cases()
    yield Case("valid single project", "smelt.yml", _dump(_SINGLE))
    minimal = {"version": 3, "project": {"root_packages": ["app"]}}
    yield Case("minimal project", "smelt.yml", _dump(minimal))
    yield Case("discovered packages", "smelt.yml", _dump({"version": 3, "project": {}}))
    for text in _STRUCTURES:
        yield Case(f"structure {text!r}", "smelt.yml", text)
    for scalar in _SCALARS:
        for key in ("reexports", "ordering", "call_argument_kinds"):
            text = (
                "version: 3\nproject: {root_packages: [app]}\n"
                f"style:\n  {key}: {scalar}\n"
            )
            yield Case(f"scalar {key}={scalar!r}", "smelt.yml", text)
        limit_rule = (
            "version: 3\nproject: {root_packages: [app]}\n"
            f"tests:\n  mirror_suffixes: {scalar}\n"
            f"rules:\n  complexity/excess-positional-parameters:\n    max: {scalar}\n    severity: warning\n"
        )
        yield Case(f"scalar limit={scalar!r}", "smelt.yml", limit_rule)
    yield from _sampled(
        (
            Case(label, "smelt.yml", _dump(document))
            for label, document in _mutations(_SINGLE)
        ),
        generator,
        limit,
    )


def _workspace_cases(generator: random.Random, limit: int) -> Iterator[Case]:
    root = _WORKSPACE_ROOT | {"version": 4}
    yield Case("v4 workspace", "smelt.yml", _dump(root))
    yield Case(
        "v4 workspace default on v3 member layers",
        "smelt.yml",
        _dump(root | {"architecture": {"default_third_party": "deny"}}),
    )
    member = _WORKSPACE_MEMBER | {
        "version": 4,
        "architecture": {
            "layer_root": "a",
            "layers": {"domain": {}, "app": {"may_depend_on": ["domain"]}},
        },
    }
    yield Case("v4 member", "packages/a/smelt.yml", _dump(member))
    yield Case("valid workspace", "smelt.yml", _dump(_WORKSPACE_ROOT))
    yield Case("selected member", "packages/a/smelt.yml", _dump(_WORKSPACE_MEMBER))
    root_cases = (
        Case(f"root {label}", "smelt.yml", _dump(document))
        for label, document in _mutations(_WORKSPACE_ROOT)
    )
    member_cases = (
        Case(f"member {label}", "packages/a/smelt.yml", _dump(document))
        for label, document in _mutations(_WORKSPACE_MEMBER)
    )
    yield from _sampled(root_cases, generator, limit // 3)
    yield from _sampled(member_cases, generator, limit)


def _composed_cases(generator: random.Random, limit: int) -> Iterator[Case]:
    child: dict[str, Any] = {
        "extends": "base.yml",
        "style": {"reexports": "all"},
        "overrides": {"api": {"style": {"reexports": "alias"}}},
        "rules": {
            "modeling": "warning",
            "complexity/excess-positional-parameters": "off",
        },
        "ignore": [
            {
                "rule": "complexity/forbidden-nested-conditional",
                "paths": ["app/x.py"],
                "reason": "new",
            }
        ],
    }
    yield Case("valid extends", "smelt.yml", _dump(child))
    parents: tuple[object, ...] = (
        "missing.yml",
        "smelt:strict",
        "/abs.yml",
        "a://b",
        "",
        "smelt.yml",
        ["base.yml"],
        ["base.yml", "base.yml"],
        ["base.yml", "missing.yml"],
        ["base.yml", 3],
        ["smelt:strict"],
        [],
        "pkg:smelt_absent_policy/base.yml",
        "pkg:smelt_absent_policy",
        "pkg:smelt_absent_policy/../base.yml",
        "pkg:1policy/base.yml",
    )
    for parent in parents:
        yield Case(
            f"extends {parent!r}",
            "smelt.yml",
            _dump({**child, "extends": parent}),
        )
    for label, document in _DORMANT_PROJECTS.items():
        for bases in (["dormant.yml"], ["base.yml", "dormant.yml"]):
            project = {"version": 4, "project": {"root_packages": ["app"]}}
            yield Case(
                f"dormant rule {label} extends {bases}",
                "smelt.yml",
                _dump({**project, "extends": bases, **document}),
            )
    yield Case("valid extended lists", "smelt.yml", _dump(_LISTS_PROJECT))
    for label, document in _LISTS_EXTENSIONS.items():
        fragment = {**_LISTS_PROJECT, "architecture": {}, "docs": {}, "style": {}}
        yield Case(
            f"extended list with {label}",
            "smelt.yml",
            _dump({**fragment, **document}),
        )
    yield from _sampled(
        (
            Case(f"extended list {label}", "smelt.yml", _dump(document))
            for label, document in _mutations(_LISTS_PROJECT)
        ),
        generator,
        limit,
    )
    yield from _sampled(
        (
            Case(f"child {label}", "smelt.yml", _dump(document))
            for label, document in _mutations(child)
        ),
        generator,
        limit,
    )


class _Tally:
    def __init__(self, *, limit: int) -> None:
        self.limit = limit
        self.total = 0
        self.same = 0
        self.valid = 0
        self.labeled = 0
        self.crashed = 0
        self.different = 0

    def compare(
        self, root: Path, case: Case, native: Path, *, restore: bool = True
    ) -> None:
        path = root / case.file
        original = path.read_bytes() if restore and path.exists() else None
        try:
            if restore:
                path.write_bytes(case.text.encode("utf-8"))
            expected = _python_result(path)
            actual = _native_result(path, native)
        finally:
            if restore:
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)
        self.total += 1
        if expected.get("crash"):
            self.crashed += 1
            if actual.get("ok"):
                self._report(case, "python crashed, rust accepted the file")
            return
        if not expected["ok"] and not actual["ok"]:
            expected["error"] = _normalized(expected["error"])
            actual["error"] = _normalized(actual["error"])
            if _PYTHON_LABELS.search(expected["error"]):
                difference = _labeled_difference(expected["error"], actual["error"])
                if difference is None:
                    self.labeled += 1
                else:
                    self._report(case, difference)
                return
        difference = _first_difference(expected, actual)
        if difference is None:
            self.same += 1
            self.valid += bool(expected["ok"])
            return
        self._report(case, difference)

    def _report(self, case: Case, difference: str) -> None:
        self.different += 1
        if self.different <= self.limit:
            _emit(f"DIFFERENT {case.label}\n  {difference}")

    def summary(self) -> str:
        return (
            f"{self.total} cases: {self.same} identical ({self.valid} valid), "
            f"{self.labeled} with Python-only union labels, "
            f"{self.crashed} where Python crashed, {self.different} different"
        )


def _normalized(message: str) -> str:
    message = re.sub(r"/blob/[^/]+/docs/upgrading", "/blob/REF/docs/upgrading", message)
    message = re.sub(r"invalid YAML:.*", "invalid YAML", message, flags=re.DOTALL)
    message = re.sub(r"(cannot read [^\n]*?): [^\n]*", r"\1", message)
    return re.sub(
        r"cannot discover workspace from pyproject\.toml: .*",
        "cannot discover workspace",
        message,
    )


def _labeled_difference(python: str, rust: str) -> str | None:
    """Rust omits Python's internal union branches; everything else must agree."""
    expected = {_PYTHON_LABELS.sub("", line) for line in python.splitlines()}
    actual = set(rust.splitlines())
    if extra := actual - expected:
        return f"only rust: {sorted(extra)}"
    # The string branch of a mapping entry carries no information about the entry.
    locations = {
        _PYTHON_LABELS.sub("", line).split(": ", 1)[0]
        for line in python.splitlines()
        if ".str:" not in line
    }
    if missing := locations - {line.split(": ", 1)[0] for line in actual}:
        return f"only python: {sorted(missing)}"
    return None


def _first_difference(left: Any, right: Any, path: str = "") -> str | None:
    if isinstance(left, dict) and isinstance(right, dict):
        return _mapping_difference(left, right, path)
    if isinstance(left, list) and isinstance(right, list):
        return _list_difference(left, right, path)
    return None if left == right else f"{path}: python {left!r} / rust {right!r}"


def _mapping_difference(
    left: dict[str, Any], right: dict[str, Any], path: str
) -> str | None:
    for key in left.keys() | right.keys():
        if key not in left or key not in right:
            return f"{path}.{key}: only in {'rust' if key in right else 'python'}"
        found = _first_difference(left[key], right[key], f"{path}.{key}")
        if found:
            return found
    return None


def _list_difference(left: list[Any], right: list[Any], path: str) -> str | None:
    if len(left) != len(right):
        return f"{path}: {left!r} != {right!r}"
    for index, (first, second) in enumerate(zip(left, right, strict=True)):
        found = _first_difference(first, second, f"{path}[{index}]")
        if found:
            return found
    return None


def _native_result(path: Path, native: Path) -> dict[str, Any]:
    result = subprocess.run(
        [str(native), "--internal-config", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        return {"ok": False, "error": f"rust failed: {result.stderr}"}
    described: dict[str, Any] = json.loads(result.stdout)
    return described


def _python_result(path: Path) -> dict[str, Any]:
    try:
        loaded = load_config(path)
    except ConfigError as error:
        return {"ok": False, "error": str(error)}
    except Exception as error:  # noqa: BLE001 -- a crash is a compared result
        return {"ok": False, "crash": repr(error), "error": repr(error)}
    described: dict[str, Any] = json.loads(json.dumps(_describe(loaded)))
    return described


def _dump_model(model: Any) -> Any:
    return model.model_dump(mode="json", by_alias=True)


def _contracts(structure: Any) -> dict[str, Any]:
    return {
        name: {
            "style_location": contract.style_location,
            "style_override": contract.style_override,
        }
        for name, contract in structure.contracts.items()
    }


def _rules(settings: Any) -> dict[str, Any]:
    return {
        key: _dump_model(value) if isinstance(value, RuleOverride) else value
        for key, value in settings.items()
    }


def _describe(loaded: Any) -> dict[str, Any]:
    config = loaded.config
    base = config.workspace_base
    return {
        "ok": True,
        "config": _dump_model(config),
        "structure": _dump_model(config.structure),
        "contracts": _contracts(config.structure),
        "members": {
            path: {
                "structure": _dump_model(member.structure),
                "contracts": _contracts(member.structure),
                "packages": list(member.packages),
            }
            for path, member in config.members.items()
        },
        "workspace_base": None
        if base is None
        else {
            "config": _dump_model(base),
            "structure": _dump_model(base.structure),
        },
        "workspace_packages": {
            path: list(names) for path, names in config.workspace_packages.items()
        },
        "rule_layers": [_rules(layer) for layer in config.rule_layers],
        "strict_coverage": config.strict_coverage,
        "warnings": [
            {"path": issue.path, "message": issue.message, "source": issue.source}
            for issue in loaded.warnings
        ],
        "path": loaded.path.as_posix(),
        "inputs": [path.as_posix() for path in loaded.inputs],
        "origins": dict(loaded.origins),
        "member": loaded.member,
        "rule_sources": list(loaded.rule_sources),
    }


if __name__ == "__main__":
    raise SystemExit(main())
