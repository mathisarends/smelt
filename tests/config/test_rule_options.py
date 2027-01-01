from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from smelt.config.models import PackagePolicy
from smelt.config.rule_options import RULE_OPTIONS
from smelt.engine.rules.settings import RuleSettings
from smelt.rules.registry import build_rule_set
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


_PROLOGUE = "version: 6\nproject: {root_packages: [app]}\n"


def _project(tmp_path: Path, fragment: str, *, base: str = "") -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": _PROLOGUE + fragment,
            "base.yml": base,
            "app/__init__.py": "",
            "app/service/__init__.py": "",
            "app/service/requests.py": (
                "# Process the request.\n"
                "def request(user, order, count, retry):\n"
                '    """Submit an order."""\n'
                "    return count\n"
            ),
        },
    )


def test_option_owners_are_real_rules_and_cover_every_convention() -> None:
    assert RULE_OPTIONS.keys() <= {rule.code for rule in build_rule_set().rules}
    owned = {
        name
        for spec in RULE_OPTIONS.values()
        for name in (*spec.fields.values(), *spec.defaults, spec.group)
        if name is not None
    }
    assert owned == {*PackagePolicy.model_fields, "file_naming", "forbidden_names"}


def test_flags_and_options_are_sufficient_to_enable_checks(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """rules:
  layout/forbidden-comment: on
  layout/forbidden-docstring: {except: [interfaces]}
  layout/import-style-convention: {style: relative, max_relative_level: 1}
  modeling/missing-dataclass-option: {required: [frozen, slots]}
  complexity/excess-positional-parameters: {max: 3}
""",
    )
    policy = load_config(root / "smelt.yml").config.structure
    assert policy.comments == "forbid"
    assert policy.docstrings == "interfaces"
    assert policy.dataclass_options == ("frozen", "slots")
    assert policy.imports is not None
    assert policy.imports.style == "relative"
    assert policy.max_positional_parameters == 3
    assert {v.code for v in violations(root)} == {
        "layout/forbidden-comment",
        "layout/forbidden-docstring",
        "complexity/excess-positional-parameters",
    }


def test_parameters_reactivate_a_rule_disabled_in_a_base(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """extends: [base.yml]
rules:
  layout/forbidden-comment: off
  complexity/excess-positional-parameters: {max: 3}
  layout/forbidden-docstring: {except: []}
""",
        base="""rules:
  layout/forbidden-comment: on
  complexity/excess-positional-parameters: off
  layout/forbidden-docstring: off
""",
    )

    assert {v.code for v in violations(root)} == {
        "layout/forbidden-docstring",
        "complexity/excess-positional-parameters",
    }


def test_partial_parameters_keep_the_options_of_a_base(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """extends: [base.yml]
rules:
  layout/forbidden-docstring: {readers: [app.tools.tool]}
  layout/import-style-convention: on
overrides:
  - match: app.service
    rules:
      layout/forbidden-docstring: {attribute_readers: [app.tools.Model]}
""",
        base="""rules:
  layout/forbidden-docstring: {except: [interfaces]}
  layout/import-style-convention: {style: absolute}
""",
    )
    (root / "app/service/ports.py").write_text(
        "from typing import Protocol\n\n\n"
        'class Port(Protocol):\n    """Send the request."""\n',
        encoding="utf-8",
    )

    policy = load_config(root / "smelt.yml").config.structure

    assert policy.docstrings == "interfaces"
    assert policy.docstring_readers == ("app.tools.tool",)
    assert policy.imports is not None
    assert policy.imports.style == "absolute"
    assert policy.contracts["app.service"].docstrings is None
    assert [(v.code, v.path) for v in violations(root)] == [
        ("layout/forbidden-docstring", "app/service/requests.py")
    ]


def test_partial_parameters_without_a_base_use_the_defaults(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "rules:\n  layout/forbidden-docstring: {readers: [app.tools.tool]}\n",
    )

    assert load_config(root / "smelt.yml").config.structure.docstrings == "forbid"


def test_a_switch_keeps_the_options_an_outer_scope_sets(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """extends: [base.yml]
rules:
  layout/module-name-convention: on
overrides:
  - match: app.service
    rules:
      layout/import-style-convention: on
      idioms/prefer-match-type-dispatch: on
""",
        base="""rules:
  layout/module-name-convention: {forbidden_names: [helpers]}
  layout/import-style-convention: {max_relative_level: 3}
  idioms/prefer-match-type-dispatch: {min_branches: 5}
""",
    )
    assert violations(root) == []

    policy = load_config(root / "smelt.yml").config.structure

    assert policy.forbidden_names == ("helpers",)
    assert policy.private_modules is None
    assert policy.contracts["app.service"].imports is None
    assert policy.contracts["app.service"].type_dispatch is None


def test_package_options_remain_local_and_keep_their_reason(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """rules:
  layout/forbidden-comment: on
overrides:
  - match: app.service
    rules:
      layout/forbidden-comment: off
      layout/forbidden-docstring: {except: [interfaces], reason: Public API}
""",
    )
    policy = load_config(root / "smelt.yml").config.structure
    assert policy.docstrings is None
    assert policy.contracts["app.service"].reasons["docstrings"] == "Public API"
    assert [v.code for v in violations(root)] == ["layout/forbidden-docstring"]


def test_extending_a_rule_list_preserves_the_base_entries(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "extends: [base.yml]\nrules:\n"
        "  modeling/missing-dataclass-option: {required: {extend: [kw_only]}}\n",
        base="rules:\n  modeling/missing-dataclass-option: {required: [frozen]}\n",
    )
    loaded = load_config(root / "smelt.yml")
    assert loaded.config.structure.dataclass_options == ("frozen", "kw_only")
    assert [item.key for item in loaded.extended_lists()] == [
        "rules.modeling/missing-dataclass-option.required"
    ]


def test_invalid_inherited_option_points_to_its_file_and_rule(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "extends: [base.yml]",
        base="rules:\n  layout/import-style-convention: {style: sideways}\n",
    )
    with pytest.raises(ConfigError) as error:
        _validate(root)
    issue = error.value.issues[0]
    assert issue.path == "rules.layout/import-style-convention.style"
    assert issue.source == "base.yml"


@pytest.mark.parametrize(
    ("fragment", "error"),
    [
        ("style: {comments: forbid}", "smelt config migrate"),
        (
            "overrides: [{match: app, style: {comments: forbid}}]",
            "smelt config migrate",
        ),
        ("rules: {layout/forbidden-comment: {}}", "must set a state"),
        ("rules: {layout/forbidden-comment: {max: 4}}", "max"),
        ("rules: {layout/forbidden-docstring: {except: [all]}}", "interfaces"),
        ("rules: {layout/forbidden-docstring: {required: [slots]}}", "required"),
        ("rules: {modeling/anonymous-tuple-record: {min_items: 1}}", "min_items"),
    ],
)
def test_invalid_options_fail_loudly(tmp_path: Path, fragment: str, error: str) -> None:
    root = _project(tmp_path, fragment)
    with pytest.raises(ConfigError, match=error):
        _validate(root)


def _validate(root: Path) -> None:
    loaded = load_config(root / "smelt.yml")
    RuleSettings(build_rule_set(loaded), loaded)
