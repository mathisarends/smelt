from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from tests.config.conftest import ROOT, workspace
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


def test_member_structure_becomes_a_contract_for_each_member_package(
    tmp_path: Path,
) -> None:
    root = workspace(
        tmp_path,
        {
            "services/api/src/admin/__init__.py": "",
            "services/api/smelt.yml": "rules: {complexity/excess-positional-parameters: {severity: warning, max: 2}}\narchitecture:\n  packages:\n    http: {match: api.http, public: ['.']}\n",
            "packages/core/smelt.yml": "style: {future_annotations: forbid}\n",
        },
    )

    contracts = load_config(root / "smelt.yml").config.structure.contracts

    assert {name: c.match for name, c in contracts.items()} == {
        "packages/core": "core",
        "services/api:admin": "admin",
        "services/api:api": "api",
        "services/api:http": "api.http",
    }
    assert contracts["services/api:api"].max_positional_parameters == 2
    assert contracts["packages/core"].future_annotations == "forbid"


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("dataclass_options", "[]"),
        ("future_annotations", "allow"),
    ],
)
def test_member_style_changes_to_root_values_require_reasons(
    tmp_path: Path, option: str, value: str
) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": ROOT + "extends: base.yml\n",
            "base.yml": """
                style:
                  dataclass_options: [slots]
                  future_annotations: when-needed
                """,
            "packages/core/smelt.yml": f"style: {{{option}: {value}}}\n",
        },
    )

    with pytest.raises(ConfigError, match="requires a reason") as caught:
        load_config(root / "smelt.yml")

    [issue] = caught.value.issues
    assert issue.path == f"style.{option}"
    assert issue.source
    assert issue.source.endswith("packages/core/smelt.yml")


def test_member_style_reasons_survive_compilation(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": ROOT
            + "rules: {complexity/excess-positional-parameters: {severity: warning, max: 3}}\n"
            + "style: {dataclass_options: [slots]}\n",
            "packages/core/smelt.yml": """
                rules:
                  complexity/excess-positional-parameters: {max: 0, reason: " Prefer named arguments. "}
                style:
                  dataclass_options: {value: [], reason: Generated classes predate slots.}
                """,
            "services/api/smelt.yml": """
                rules:
                  complexity/excess-positional-parameters: {max: 3}
                style:
                  future_annotations: when-needed
                """,
        },
    )

    config = load_config(root / "smelt.yml").config
    contract = config.structure.contracts["packages/core"]
    data = config.model_dump(mode="json", by_alias=True)

    assert contract.max_positional_parameters == 0
    assert contract.dataclass_options == ()
    assert contract.reasons == {
        "max_positional_parameters": "Prefer named arguments.",
        "dataclass_options": "Generated classes predate slots.",
    }
    assert data["members"]["packages/core"]["style"]["dataclass_options"] == {
        "value": [],
        "reason": "Generated classes predate slots.",
    }
    assert (
        config.structure.contracts["services/api"].future_annotations == "when-needed"
    )


def test_root_style_override_cannot_target_a_member(
    tmp_path: Path,
) -> None:
    member = "services/api/smelt.yml"
    root = workspace(
        tmp_path,
        {
            "smelt.yml": ROOT
            + "overrides:\n  domain: {match: api.*, style: {future_annotations: forbid}}\n",
            member: """
                overrides:
                  legacy:
                    match: api.legacy
                    style:
                      future_annotations: allow
                """,
        },
    )

    with pytest.raises(ConfigError, match="owning member config") as caught:
        load_config(root / "smelt.yml")

    assert caught.value.issues[0].path == "overrides.domain.match"
    write_project(root, {"smelt.yml": ROOT + "style: {future_annotations: forbid}\n"})
    write_project(
        root,
        {
            member: """
                overrides:
                  legacy:
                    match: api.legacy
                    style:
                      future_annotations: allow
                      reasons: {future_annotations: Legacy modules use forward references.}
                """,
        },
    )
    data = load_config(root / "smelt.yml").config.model_dump(mode="json")
    assert data["members"]["services/api"]["overrides"]["legacy"]["style"][
        "future_annotations"
    ] == {"value": "allow", "reason": "Legacy modules use forward references."}


def test_member_paths_are_relative_to_the_member(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "services/api/smelt.yml": """
                project:
                  exclude: [{path: src/api/generated/**, reason: Generated client.}]
                ignore:
                  - {rule: complexity, paths: [tests/**], reason: Table-driven fixtures.}
                """,
        },
    )

    config = load_config(root / "smelt.yml").config

    assert config.project.exclude_patterns == ["services/api/src/api/generated/**"]
    assert config.ignore[0].paths == ("services/api/tests/**",)
