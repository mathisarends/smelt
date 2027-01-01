from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from smelt.config.models import RuleOverride
from smelt.config.strict_yaml import load_yaml
from smelt.engine.config_migration import migrated_config, review_migration
from smelt.engine.effective_policy import effective_policy
from smelt.engine.migrated_files import preview
from smelt.engine.rules.settings import RuleSettings
from smelt.rules.registry import build_rule_set
from tests.helpers import MEMBER_BOUNDARIES, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig


def _states(loaded: LoadedConfig) -> set[str]:
    settings = RuleSettings(build_rule_set(loaded), loaded)
    return {
        rule.name
        for rule in settings.rules.rules
        if settings.global_value(rule) == "on"
    }


def test_preview_preserves_rules_limits_and_package_contracts(tmp_path: Path) -> None:
    base = """# Shared conventions
style:
  comments: forbid
  docstrings: interfaces
  attribute_docstring_readers: []
  private_modules: forbid
  forbidden_names: [helpers]
  imports: relative
  module_import_exemptions: [facades, wiring]
  ordering: {constants_first: true}
  future_annotations: when-needed
  dataclass_options: [frozen, slots]
rules:
  layout/definition-order: on
  complexity/excess-module-imports: {max: 10}
  complexity/excess-positional-parameters: off
"""
    config = """version: 5
project: {root_packages: [app]}
extends: [base.yml]
rules:
  complexity/excess-positional-parameters: {max: 4}
overrides:
  - match: app.api
    style:
      comments: allow
      imports: {value: absolute, reason: External clients copy these imports.}
"""
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "base.yml": base,
            "app/__init__.py": "",
            "app/api/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    original = load_config(path)
    files = migrated_config(path)
    review_migration(path, files)
    migrated = load_config(path, store=preview(files))

    assert path.read_text(encoding="utf-8") == config
    assert (root / "base.yml").read_text(encoding="utf-8") == base
    assert migrated.config.version == 6
    assert _states(migrated) == _states(original) - {"meta/uncovered-package-facade"}
    assert "complexity/excess-positional-parameters" not in _states(migrated)
    assert migrated.config.style == original.config.style
    assert migrated.config.structure.max_module_imports == 10
    assert migrated.config.structure.max_positional_parameters == 4
    contract = migrated.config.structure.contracts["app.api"]
    assert contract.reasons["imports"] == "External clients copy these imports."
    assert contract.rules["layout/forbidden-comment"] == "off"
    assert contract.imports is not None
    assert contract.imports.style == "absolute"

    for file in files.values():
        file.path.write_bytes(file.content)
    assert all(not file.changed for file in migrated_config(path).values())


def test_workspace_member_inherits_the_format_and_keeps_reasons(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "style: {imports: relative}\n",
            "packages/core/smelt.yml": "style:\n  imports: {value: absolute, reason: This is a published API.}\n",
        },
    )
    path = root / "smelt.yml"
    files = migrated_config(path)
    review_migration(path, files)
    loaded = load_config(path, store=preview(files))
    member = loaded.config.members["packages/core"]
    assert member.version == 6
    assert member.structure.reasons["imports"] == "This is a published API."
    assert member.structure.imports is not None
    assert member.structure.imports.style == "absolute"


def test_invalid_convention_never_allows_a_partial_write(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nextends: base.yml\n",
            "base.yml": "style: {not_a_convention: forbid}\n",
        },
    )
    with pytest.raises(ConfigError, match="not_a_convention"):
        migrated_config(root / "smelt.yml")
    assert (root / "base.yml").read_text(
        encoding="utf-8"
    ) == "style: {not_a_convention: forbid}\n"


def test_resolved_yaml_uses_the_same_syntax_and_can_be_reloaded(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """version: 6
project: {root_packages: [app]}
rules:
  layout/forbidden-docstring: {except: [interfaces]}
  layout/forbidden-comment: on
  modeling/anonymous-tuple-record: {min_items: 3}
  layout/definition-order: {constants_first: true}
""",
            "app/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    loaded = load_config(path)
    policy = effective_policy(RuleSettings(build_rule_set(loaded), loaded))
    text = policy.to_yaml()
    assert "style." not in text
    data = load_yaml(text)
    assert isinstance(data, dict)
    assert "style" not in data
    assert data["rules"]["layout/forbidden-docstring"] == {"except": ["interfaces"]}
    assert data["rules"]["modeling/anonymous-tuple-record"] == {"min_items": 3}
    path.write_text(text, encoding="utf-8")
    assert _states(load_config(path)) == _states(loaded)


@pytest.mark.parametrize(
    ("prior", "middle", "own", "enabled"),
    [
        ("on", "complexity: off", "", False),
        ("on", "complexity/: off", "", False),
        ("on", "ALL: off", "", False),
        ("off", "complexity/excess-positional-parameters: on", "", True),
        ("", "", "complexity: off, ", True),
    ],
)
def test_preserve_parameter_only_decisions_across_layers(
    tmp_path: Path, prior: str, middle: str, own: str, enabled: bool
) -> None:
    rule = "complexity/excess-positional-parameters"
    parent = f"{rule}: {prior}" if prior else ""
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nextends: base.yml\n"
            f"rules: {{{own}{rule}: {{max: 4}}}}\n",
            "base.yml": f"extends: first.yml\nrules: {{{middle}}}\n",
            "first.yml": f"rules: {{{parent}}}\n",
            "app/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    previous = _states(load_config(path))
    assert (rule in previous) is enabled
    files = migrated_config(path)
    review_migration(path, files)
    migrated = load_config(path, store=preview(files))
    assert _states(migrated) == previous - {"meta/uncovered-package-facade"}
    assert migrated.config.structure.max_positional_parameters == 4


def test_empty_package_exception_policy_remains_an_opt_out(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """version: 5
project: {root_packages: [app]}
style:
  errors: {base: app.errors.ApplicationError}
  third_party_reexports: []
  file_naming: {}
overrides:
  api:
    match: app.api
    style: {errors: {}}
""",
            "app/__init__.py": "",
            "app/api/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    files = migrated_config(path)
    review_migration(path, files)
    loaded = load_config(path, store=preview(files))
    assert _states(loaded) == _states(load_config(path)) - {
        "meta/uncovered-package-facade"
    }
    contract = loaded.config.structure.contracts["api"]
    assert contract.rules["modeling/prefer-domain-exception"] == "off"


@pytest.mark.parametrize(
    ("items", "entry"),
    [
        pytest.param(
            "      - asyncio.subprocess.Process\n      - fastmcp.Client\n",
            "  complexity/excess-attribute-depth: "
            "{namespace_types: [asyncio.subprocess.Process, fastmcp.Client]}\n",
            id="plain list becomes one line",
        ),
        pytest.param(
            "      - asyncio.subprocess.Process\n"
            "      # Clients expose nested resources.\n"
            "      - fastmcp.Client\n",
            "  complexity/excess-attribute-depth:\n"
            "    namespace_types:\n"
            "      - asyncio.subprocess.Process\n"
            "      # Clients expose nested resources.\n"
            "      - fastmcp.Client\n",
            id="commented list keeps its lines",
        ),
    ],
)
def test_moved_block_list_stays_valid_before_the_next_section(
    tmp_path: Path, items: str, entry: str
) -> None:
    path = tmp_path / "smelt.yml"
    path.write_text(
        "version: 5\nproject: {root_packages: [app]}\n\n"
        "style:\n  navigation:\n    namespace_types:\n"
        f"{items}\ntests:\n  layout: none\n",
        encoding="utf-8",
    )
    write_project(tmp_path, {"app/__init__.py": ""})

    migrated = migrated_config(path)[path].after
    path.write_text(migrated, encoding="utf-8")

    assert entry in migrated
    assert violations(tmp_path) == []


def test_current_unversioned_bases_and_overrides_are_left_intact(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 6\nproject: {root_packages: [app]}\nextends: [first.yml, next.yml]\n",
            "first.yml": "rules: {complexity/excess-positional-parameters: off}\n",
            "next.yml": "rules: {complexity/excess-positional-parameters: {max: 4}}\n"
            "overrides: {api: {match: app.api, rules: {modeling/anonymous-tuple-record: {min_items: 4}}}}\n",
            "app/__init__.py": "",
            "app/api/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    files = migrated_config(path)
    assert {file.path.name: file.changed for file in files.values()} == {
        "smelt.yml": False,
        "first.yml": False,
        "next.yml": False,
    }


@pytest.mark.parametrize(
    ("policy", "enabled"),
    [
        ("rules: {api/prefer-facade-import: on}", True),
        (
            "rules: {api/prefer-facade-import: on, meta/uncovered-package-facade: off}",
            False,
        ),
        ("rules: {api/prefer-facade-import: on, meta: off}", False),
        ("rules: {api/prefer-facade-import: on, meta/: off}", False),
        (
            "overrides: {package: {match: app.orders, rules: {api/prefer-facade-import: on}}}",
            True,
        ),
        ("style: {third_party_reexports: [sqlalchemy]}", True),
    ],
)
def test_migration_preserves_facade_checks_with_an_import_convention(
    tmp_path: Path, policy: str, enabled: bool
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nextends: common.yml\n",
            "common.yml": policy + "\n",
            "app/__init__.py": "",
            "app/orders/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    previous = _states(load_config(path))
    assert ("meta/uncovered-package-facade" in previous) is enabled
    files = migrated_config(path)
    review_migration(path, files)
    migrated = load_config(path, store=preview(files))
    assert _states(migrated) == previous


_SOURCES = {
    "app/__init__.py": "",
    "app/core/__init__.py": "",
    "app/core/rules.py": """\"\"\"Explain the module.\"\"\"


def kind(value: object) -> dict[str, object]:
    \"\"\"Describe the value.\"\"\"
    # Fail for unknown values.
    if isinstance(value, int):
        return {"kind": "int", "size": 1, "value": value}
    elif isinstance(value, str):
        return {"kind": "str", "size": 2, "value": value}
    elif isinstance(value, bytes):
        return {"kind": "bytes", "size": 3, "value": value}
    raise ValueError("unknown")
""",
    "app/errors.py": "class AppError(Exception):\n    pass\n",
    "app/other.py": "# Leave this note.\nVALUE = 1\n",
    "deploy.yaml": "name: app\n",
}


@pytest.mark.parametrize(
    ("base", "project", "expected"),
    [
        pytest.param(
            "style: {comments: allow}",
            "overrides: {core: {match: app.core, style: {comments: forbid}}}",
            {"layout/forbidden-comment"},
            id="a package forbids what the project allows",
        ),
        pytest.param(
            "style: {errors: {}}\nrules: {modeling/prefer-domain-exception: on}",
            "style: {errors: {base: app.errors.AppError}}",
            {"modeling/prefer-domain-exception"},
            id="a project names the exception its base leaves open",
        ),
        pytest.param(
            "style: {docstring_readers: [app.tools.tool]}",
            "style: {docstrings: forbid}",
            {"layout/forbidden-docstring"},
            id="a base lists only docstring readers",
        ),
        pytest.param(
            "style: {file_naming: {yaml_extension: yml}}",
            "style: {file_naming: {}}",
            {"layout/file-name-convention"},
            id="an empty mapping keeps the options of the base",
        ),
        pytest.param(
            "{}",
            "overrides: {core: {match: app.core, rules: "
            "{modeling/anonymous-dict-return: {min_keys: 3}}}}",
            {"modeling/anonymous-dict-return"},
            id="only a package sets a parameter",
        ),
        pytest.param(
            "rules: {layout/forbidden-comment: on, layout/forbidden-docstring: on}",
            "overrides: {core: {match: app.core, style: {docstrings: forbid}}}",
            {"layout/forbidden-docstring"},
            id="a rule without a policy stays quiet",
        ),
        pytest.param(
            "style: {type_dispatch: {min_branches: 4}}",
            "style: {comments: forbid}\noverrides: {core: {match: app.core, rules: "
            "{idioms/prefer-match-type-dispatch: on}}}",
            {"layout/forbidden-comment"},
            id="a package switch keeps the limit of the project",
        ),
        pytest.param(
            "style: {future_annotations: when-needed, comments: forbid}",
            "style: {future_annotations: allow}",
            {"layout/forbidden-comment"},
            id="a project allows future imports again",
        ),
    ],
)
def test_migration_reports_the_same_findings_across_scopes(
    tmp_path: Path, base: str, project: str, expected: set[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            **_SOURCES,
            "app/future.py": "from __future__ import annotations\n\nVALUE = 1\n",
            "base.yml": f"{base}\n",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
            f"extends: base.yml\n{project}\n",
        },
    )
    before = [(v.code, v.path, v.line) for v in violations(root)]

    for file in migrated_config(root / "smelt.yml").values():
        file.path.write_bytes(file.content)

    assert {code for code, _, _ in before} == expected
    assert [(v.code, v.path, v.line) for v in violations(root)] == before


def test_a_base_rule_keeps_waiting_for_its_policy(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
            "extends: base.yml\n",
            "base.yml": "rules: {modeling/prefer-domain-exception: on}\n",
            "app/__init__.py": "",
        },
    )

    files = migrated_config(root / "smelt.yml")

    assert not files[root / "base.yml"].changed


def test_a_member_keeps_its_reason_for_allowing_future_imports(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "style: {future_annotations: when-needed}\n",
            "packages/core/smelt.yml": "style:\n  future_annotations: "
            "{value: allow, reason: Generated code imports it.}\n",
        },
    )
    path = root / "smelt.yml"
    files = migrated_config(path)
    review_migration(path, files)

    member = load_config(path, store=preview(files)).config.members["packages/core"]

    assert {
        name: entry.reason
        for name, entry in member.rules.items()
        if isinstance(entry, RuleOverride) and entry.state == "off"
    } == dict.fromkeys(
        (
            "typing/forbidden-future-annotations",
            "typing/redundant-future-annotations",
        ),
        "Generated code imports it.",
    )
