import copy
import random
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

import yaml

from smelt.config.documents import JsonObject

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
    "version: 5\nversion: 2\n",
    "version: 5\nproject: &p {root_packages: [app]}\nstyle: *p\n",
    "base: &b {root_packages: [app]}\nversion: 2\nproject:\n  <<: *b\n",
    "version: 5\nproject:\n  <<: {root_packages: [app]}\n  root_packages: [other]\n",
    "version: 5\nproject:\n  <<: [{root_packages: [app]}, {source_roots: [.]}]\n",
    "version: 5\nproject:\n  <<: 1\n",
    "version: 5\nproject: &p\n  self: *p\n",
    "version: 5\nproject: {root_packages: [app]}\nrules: &r [*r]\n",
    "version: 5\nproject: *missing\n",
    "version: 5\nproject: {root_packages: [app]\n",
    "version: 5\n  project: {}\n",
    "? [a]\n: 1\n",
    "1: a\n1.0: b\n",
    "true: a\n1: b\n",
    "version: 5\nproject: {root_packages: [app]}\n1: x\n",
    "version: 5\nproject: {root_packages: [app]}\n-1: x\n",
    "version: 5\nproject: {root_packages: [app]}\nrules: {1: off}\n",
    "version: 5\nproject: {root_packages: [app]}\nrules: {null: off}\n",
    "\ufeffversion: 2\nproject: {root_packages: [app]}\n",
    "version: 5\r\nproject: {root_packages: [app]}\r\n",
    "version: 1\n",
    "version: 3\nproject: {root_packages: [app]}\n",
    "version: 4\nproject: {root_packages: [app]}\n",
    "version: 5\nrules: {layout/definition-order: error}\n",
    "version: 5\nrules: {tests/excess-patches: {severity: warning, max: 1}}\n",
    "version: 5\nrules: {modeling: hint}\n",
    "version: 3.0\nproject: {root_packages: [app]}\n",
    "version: '2'\nproject: {root_packages: [app]}\n",
    "version: true\nproject: {root_packages: [app]}\n",
)
SINGLE: JsonObject = {
    "version": 5,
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
            "domain": [],
            "application": ["domain"],
            "infrastructure": ["application", "domain"],
        },
        "layer_access": "inherited",
        "feature_paths": {"domain": "domain", "application": "application"},
        "layer_modules": {"infrastructure": ["app.infra"]},
        "third_party": {
            "everywhere": ["attrs"],
            "domain": ["pydantic"],
            "infrastructure": "any",
            "app.*.jobs": ["redis"],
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
        "discriminator_position": "first",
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
        "mirror_suffixes": True,
        "unmirrored": ["./tests/e2e/**"],
        "quality_exclude": ["tests/legacy/**"],
        "forbidden_mock_paths": ["tests/domain/**"],
        "assertion_helpers": ["tests.helpers.check"],
        "timeout_helpers": ["tests.helpers.wait"],
    },
    "rules": {
        "complexity/excess-positional-parameters": {"state": "on", "max": 4},
        "complexity/excess-module-imports": {"max": 10, "reason": "large facade"},
        "layout/excess-module-name-parts": {"state": "on", "max": 2},
        "layout/duplicate-module-prefix": "on",
        "architecture/uncovered-source": "on",
        "modeling": "off",
        "modeling/anonymous-dict-return": {"min_keys": 4},
        "modeling/anonymous-tuple-record": {"min_items": 4},
        "tests/inline-cleanup": {"repeated_cleanup": {"min_tests": 2}},
        "tests/missing-skip-reason": {"reason_pattern": "#[0-9]+"},
        "tests/duplicate-test-double": {"min_modules": 2},
        "tests/unbounded-wait": {"polling_loops": True},
        "tests/parameter-dependent-branch": {"expected_values": True},
        "tests/missing-case-id": {"max_string_length": 100},
        "tests/independent-case-loop": {"exception_loops": True},
        "layout/forbidden-nested-class": {"tests": "allow"},
    },
    "ignore": [
        {
            "rule": "complexity/excess-positional-parameters",
            "modules": ["app.legacy"],
            "paths": ["app/old.py"],
            "reason": "scheduled for removal",
        }
    ],
}
DORMANT_BASE: JsonObject = {
    "rules": {
        "api/missing-facade-export": "on",
        "modeling/prefer-domain-exception": {"state": "on", "reason": "shared"},
        "typing/redundant-future-annotations": "on",
    }
}
_DORMANT_PROJECTS: dict[str, JsonObject] = {
    "without a policy": {},
    "with a style policy": {"style": {"errors": {"base": "app.E"}}},
    "with a policy in one package": {
        "overrides": {"app": {"style": {"errors": {"base": "app.E"}}}}
    },
    "with an own entry": {"rules": {"modeling/prefer-domain-exception": "on"}},
    "with an own parameter": {
        "rules": {"modeling/prefer-domain-exception": {"state": "on"}}
    },
    "turned off": {"rules": {"modeling/prefer-domain-exception": "off"}},
    "with disabled families": {"rules": {"modeling": "off", "typing": "off"}},
    "with an opposing policy": {"style": {"future_annotations": "forbid"}},
    "with an entry in one package": {
        "overrides": {"app": {"rules": {"modeling/prefer-domain-exception": "on"}}}
    },
}
LISTS_BASE: JsonObject = {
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
_LISTS_PROJECT: JsonObject = {
    "version": 5,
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
_LISTS_EXTENSIONS: dict[str, JsonObject] = {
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
WORKSPACE_ROOT: JsonObject = {
    "version": 5,
    "project": {"workspace": "uv"},
    "architecture": {
        "members": {"packages/a": {"may_depend_on": ["packages/b"]}},
    },
    "style": {"reexports": "all", "module_docstrings": "allow"},
    "rules": {"complexity/excess-positional-parameters": "on"},
}
WORKSPACE_MEMBER: JsonObject = {
    "version": 5,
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
        "complexity/forbidden-nested-conditional": "on",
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
        "layers": {"domain": [], "app": ["domain"]},
        "layer_modules": {"domain": ["a.domain"], "app": ["a.app"]},
        "packages": {"inner": {"match": "a.core", "public": ["."]}},
    },
}


class _Mutation(NamedTuple):
    label: str
    document: JsonObject


@dataclass(frozen=True, slots=True)
class Case:
    label: str
    file: str
    text: str


def single_cases(generator: random.Random, limit: int) -> Iterator[Case]:
    yield from _format_cases()
    yield Case("valid single project", "smelt.yml", dump(SINGLE))
    minimal = {"version": 5, "project": {"root_packages": ["app"]}}
    yield Case("minimal project", "smelt.yml", dump(minimal))
    yield Case("removed baseline", "smelt.yml", dump(minimal | {"debt": "debt.json"}))
    yield Case("discovered packages", "smelt.yml", dump({"version": 5, "project": {}}))
    for text in _STRUCTURES:
        yield Case(f"structure {text!r}", "smelt.yml", text)
    for scalar in _SCALARS:
        for key in ("reexports", "ordering", "call_argument_kinds"):
            text = (
                "version: 5\nproject: {root_packages: [app]}\n"
                f"style:\n  {key}: {scalar}\n"
            )
            yield Case(f"scalar {key}={scalar!r}", "smelt.yml", text)
        limit_rule = (
            "version: 5\nproject: {root_packages: [app]}\n"
            f"tests:\n  mirror_suffixes: {scalar}\n"
            f"rules:\n  complexity/excess-positional-parameters:\n    max: {scalar}\n    state: on\n"
        )
        yield Case(f"scalar limit={scalar!r}", "smelt.yml", limit_rule)
    yield from _sampled(
        (
            Case(label, "smelt.yml", dump(document))
            for label, document in _mutations(SINGLE)
        ),
        generator,
        limit,
    )


def workspace_cases(generator: random.Random, limit: int) -> Iterator[Case]:
    yield Case(
        "version six member",
        "packages/a/smelt.yml",
        "version: 6\nrules:\n  layout/import-style-convention: {style: absolute, reason: Published.}\n",
    )
    root = WORKSPACE_ROOT | {"version": 5}
    yield Case("v4 workspace", "smelt.yml", dump(root))
    yield Case(
        "v4 workspace that closes its member layers",
        "smelt.yml",
        dump(root | {"architecture": {"third_party": {}}}),
    )
    member = WORKSPACE_MEMBER | {
        "version": 5,
        "architecture": {
            "layer_root": "a",
            "layers": {"domain": [], "app": ["domain"]},
        },
    }
    yield Case("v4 member", "packages/a/smelt.yml", dump(member))
    yield Case("valid workspace", "smelt.yml", dump(WORKSPACE_ROOT))
    yield Case("selected member", "packages/a/smelt.yml", dump(WORKSPACE_MEMBER))
    yield Case(
        "removed member baseline",
        "packages/a/smelt.yml",
        dump(WORKSPACE_MEMBER | {"debt": "debt.json"}),
    )
    root_cases = (
        Case(f"root {label}", "smelt.yml", dump(document))
        for label, document in _mutations(WORKSPACE_ROOT)
    )
    member_cases = (
        Case(f"member {label}", "packages/a/smelt.yml", dump(document))
        for label, document in _mutations(WORKSPACE_MEMBER)
    )
    yield from _sampled(root_cases, generator, limit // 3)
    yield from _sampled(member_cases, generator, limit)


def composed_cases(generator: random.Random, limit: int) -> Iterator[Case]:
    yield Case(
        "version six overrides an inherited limit",
        "smelt.yml",
        "version: 6\nextends: base.yml\nrules:\n  complexity/excess-positional-parameters: {max: 2}\n",
    )
    child: JsonObject = {
        "extends": "base.yml",
        "style": {"reexports": "all"},
        "overrides": {"api": {"style": {"reexports": "alias"}}},
        "rules": {
            "modeling": "off",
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
    yield Case("valid extends", "smelt.yml", dump(child))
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
        "pkg:policy/base.yml",
        ["base.yml", "pkg:policy/base.yml"],
    )
    for parent in parents:
        yield Case(
            f"extends {parent!r}",
            "smelt.yml",
            dump({**child, "extends": parent}),
        )
    for label, document in _DORMANT_PROJECTS.items():
        for bases in (["dormant.yml"], ["base.yml", "dormant.yml"]):
            project = {"version": 5, "project": {"root_packages": ["app"]}}
            yield Case(
                f"dormant rule {label} extends {bases}",
                "smelt.yml",
                dump({**project, "extends": bases, **document}),
            )
    yield Case("valid extended lists", "smelt.yml", dump(_LISTS_PROJECT))
    for label, document in _LISTS_EXTENSIONS.items():
        fragment = {**_LISTS_PROJECT, "architecture": {}, "docs": {}, "style": {}}
        yield Case(
            f"extended list with {label}",
            "smelt.yml",
            dump({**fragment, **document}),
        )
    yield from _sampled(
        (
            Case(f"extended list {label}", "smelt.yml", dump(document))
            for label, document in _mutations(_LISTS_PROJECT)
        ),
        generator,
        limit,
    )
    yield from _sampled(
        (
            Case(f"child {label}", "smelt.yml", dump(document))
            for label, document in _mutations(child)
        ),
        generator,
        limit,
    )


def dump(document: Any) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def _mutations(document: JsonObject) -> Iterator[_Mutation]:
    paths = list(_paths(document))
    for path in paths:
        shown = ".".join(str(part) for part in path)
        for value in _WRONG_VALUES:
            changed = copy.deepcopy(document)
            _descend(changed, path[:-1])[path[-1]] = copy.deepcopy(value)
            yield _Mutation(f"{shown} = {value!r}", changed)
        changed = copy.deepcopy(document)
        del _descend(changed, path[:-1])[path[-1]]
        yield _Mutation(f"without {shown}", changed)
    for path in [(), *paths]:
        if not isinstance(_descend(document, path), dict):
            continue
        shown = ".".join(str(part) for part in path) or "<root>"
        for key in _UNKNOWN_KEYS:
            changed = copy.deepcopy(document)
            _descend(changed, path)[key] = 1
            yield _Mutation(f"{shown} + {key}", changed)


def _paths(value: Any, prefix: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    keys: Iterable[Any]
    match value:
        case dict():
            keys = value
        case list():
            keys = range(len(value))
        case _:
            return
    for key in keys:
        yield (*prefix, key)
        yield from _paths(value[key], (*prefix, key))


def _descend(document: Any, path: tuple[Any, ...]) -> Any:
    for key in path:
        document = document[key]
    return document


def _sampled(
    cases: Iterator[Case], generator: random.Random, limit: int
) -> Iterator[Case]:
    all_cases = list(cases)
    if len(all_cases) > limit:
        all_cases = generator.sample(all_cases, limit)
    yield from all_cases


def _format_cases() -> Iterator[Case]:
    version_six = "version: 6\nproject: {root_packages: [app]}\n"
    yield Case(
        "rule-owned options",
        "smelt.yml",
        version_six
        + """\
rules:
  layout/forbidden-comment: on
  layout/forbidden-docstring: {except: [interfaces], readers: [app.tool]}
  layout/import-style-convention: {style: relative, max_relative_level: 1}
  layout/definition-order: {constants_first: true}
  layout/module-docstring-convention: {mode: require}
  layout/module-name-convention: {private_modules: forbid, forbidden_names: [utils]}
  modeling/missing-dataclass-option: {required: [frozen, slots]}
  typing/forbidden-future-annotations: {mode: when-needed}
  complexity/excess-module-imports: {max: 10, exemptions: [facades, wiring]}
  complexity/excess-positional-parameters: {max: 3}
overrides:
  - match: app
    rules:
      layout/forbidden-comment: off
      layout/forbidden-docstring: {except: [], reason: Internal.}
      modeling/str-enum-value-convention: {mode: explicit}
""",
    )
    for entry in (
        "style: {comments: forbid}",
        "rules: {layout/forbidden-docstring: {except: [all]}}",
        "rules: {layout/import-style-convention: {style: sideways}}",
        "rules: {modeling/missing-dataclass-option: {required: [unknown]}}",
        "rules: {layout/definition-order: {unknown: true}}",
        "rules: {layout/module-logger-name-convention: {name: 42}}",
        "overrides: {api: {match: app, rules: {layout/forbidden-docstring: {except: [all]}}}}",
    ):
        yield Case(f"invalid v6 {entry}", "smelt.yml", version_six + entry)
    project = "version: 5\nproject: {root_packages: [app], exclude: {'build/**': Generated.}}\n"
    yield Case(
        "v4 policy",
        "smelt.yml",
        project
        + """\
docs:
  allow: [README.md, "docs\\\\**/*.md"]
  markdown: [README.md, "docs/**/*.md"]
  prose_budgets:
    README.md: 0
    "**/SKILL.md": 500
rules:
  docs/excess-instruction-words: {max: 75}
  docs/missing-document-budget: on
architecture:
  features: app.features
  layers:
    core: []
    domain: []
    api: [domain]
  feature_paths: {core: ".", api: presentation}
  layer_modules: {api: [app.platform]}
  third_party:
    everywhere: [attrs]
    domain: [pydantic]
    api: any
    app.features.*.api.jobs: [redis]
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
    rules: {layout/definition-order: on}
  - match: app.platform
    style: {reexports: alias}
    rules: {layout/definition-order: off}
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
        '{"{member}/README.md": 400}',
        '{"docs/{member}/README.md": 400}',
        '{"{member}/{member}/README.md": 400}',
    ):
        yield Case(
            f"document budgets {budgets}",
            "smelt.yml",
            project + f"docs:\n  prose_budgets: {budgets}\n",
        )
    yield Case(
        "renamed document budgets",
        "smelt.yml",
        project + "docs:\n  budgets: {README.md: 400}\n",
    )
    for directories in (
        "[examples, misc]",
        "[1]",
        "['']",
        "[' examples']",
        "[..]",
        "[app/examples]",
        "['example*']",
        "examples",
        "{examples: Use docs.}",
    ):
        yield Case(
            f"forbidden directories {directories}",
            "smelt.yml",
            "version: 5\nproject: {root_packages: [app], "
            f"forbidden_directories: {directories}}}\n",
        )
    for names in (
        "{app.testing: Other repositories test with it.}",
        "{app.testing.render: ' Other repositories. '}",
        "{app.testing: ''}",
        "{app.testing: ' '}",
        "{app.testing: 1}",
        "{app.testing: null}",
        "{app.testing: [Other repositories.]}",
        "{'app.*': Other repositories.}",
        "{app/testing.py: Other repositories.}",
        "{'': Other repositories.}",
        "{1: Other repositories.}",
        "[app.testing]",
        "app.testing",
        "null",
    ):
        yield Case(
            f"public api {names}",
            "smelt.yml",
            f"version: 6\nproject: {{root_packages: [app], public_api: {names}}}\n",
        )
    for fields in (
        "layers: {core: []}\n  root_paths: {core: core}",
        "layers: {core: []}\n  root_paths: {core: '.'}",
        "layers: {core: []}\n  layer_modules: {core: [app.core]}\n  third_party: {core: []}",
        "layers: {core: []}\n  third_party: {core: any}",
        "layers: {core: []}\n  third_party: {core: deny}",
        "layers: {core: []}\n  third_party: {core: {default: deny, allow: [x]}}",
        "layers: {core: []}\n  third_party: {core: x}",
        "layers: {core: []}\n  third_party: {core: [not-dotted, 1]}",
        "layers: {core: []}\n  third_party: {cor: [x]}",
        "layers: {core: []}\n  third_party: [x]",
        "layers: {everywhere: []}",
        "third_party: null",
        "third_party: {}",
        "third_party: {everywhere: any}",
        "third_party: {everywhere: [x], app.a: [x]}",
        "third_party: {app.a: any}",
        "third_party: {app.a: [x, app.b]}",
        "third_party: {app.a.**: [x]}",
        "third_party: {app.a*: [x]}",
        "third_party: {'app.*.a': [x.y, x]}",
        "third_party: {ghost.a: [x]}",
        "layer_root: null",
        "layer_root: app\n  layer_access: exact\n  layers: {core: [api], api: [core]}",
        "layer_root: app\n  layer_access: inherited\n  layers: {core: [api], api: [core]}",
        "layer_access: transitive",
        "layer_root: app\n  layers: {core: [], api: [core]}\n  layer_modules: {api: [app.core]}",
        "layer_root: app\n  shared: [app.core]\n  layers: {core: []}",
        "features: app.features\n  layers: {features: [], core: []}",
        "layer_modules: {ghost: [app.ghost]}",
        "features: {root: app.f, layer_paths: by_name}",
        "features: app.f\n  layers: {api: [ghost]}",
        "features: app.f\n  layers: {api: [], core: []}\n  feature_paths: {core: api}",
        "features: app.f\n  layers: {api: [], core: []}\n  feature_paths: {api: core}",
        "features: app.f\n  layers: {api: [], core: []}\n  feature_paths: {core: null}",
        "features: app.f\n  layers: {f: []}\n  feature_paths: {f: null}",
        "features: app.f\n  layers: {f: []}\n  feature_paths: {f: null}\n  layer_modules: {f: [app.f]}",
        "features: {pattern: 'app.{feature}'}\n  layers: {core: []}\n  feature_paths: {core: null}",
        "features: {pattern: 'app.{feature}'}\n  layer_root: app\n  layers: {core: []}\n  feature_paths: {core: null}",
        "layer_root: app\n  layers: {core: []}\n  root_paths: {core: null}",
        "layers: {core: {root_path: '.'}}",
        "features: {root: app.features}\n  layers: {api: {feature_path: '.'}}",
        "packages: {a: {match: app.a, public: ['.', api], public_by_consumer: {app.b.**: ['.']}}}",
        "packages: {a: {match: app.a, public: [api], public_by_consumer: {app.b: [private]}}}",
        "packages: {a: {match: app.a, public_by_consumer: {app.b: []}}}",
        "packages: {a: {match: app.a, public: [api], public_by_consumer: {app.*: []}}}",
        "packages: {a: {match: app.a, public: [api], symbols: {api: {app.b: [load]}}}}",
        "packages: {a: {match: app.a, public: [api], symbols: {api: {app.*: [load]}}}}",
        "layers: {core: {feature_path: core}}",
        "layers: {core: {path: core}}",
        "default_third_party: deny",
        "layer_root: app/invalid",
        "importers: {sdk: {only: [app.features]}}",
        "cross_feature: {allow: {a.api: []}}",
        "layers: {api: []}\n  cross_feature: {dependencies: {a: [b], c: []}, exposes: {b: [api]}}",
        "layers: {api: []}\n  cross_feature: {exposes: {b: [ghost]}}",
        "cross_feature: {dependencies: {a: b}}",
        "cross_feature: {allow: [api -> api], dependencies: {a: [b]}}",
        "cross_feature: {default: allow, exposes: {b: [api]}}",
        "packages: [{match: []}]",
        "optional_import_entries: [app]",
        "optional_imports: {extras: {x: {entries: [app], add_entries: [app.cli]}}}",
    ):
        yield Case(
            f"v4 {fields}", "smelt.yml", project + "architecture:\n  " + fields + "\n"
        )
