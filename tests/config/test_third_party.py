from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config, parse_config
from tests.config.conftest import workspace
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config.architecture import ArchitectureConfig

_LAYERS = {"layer_root": "app", "layers": {"domain": [], "infra": ["domain"]}}


def _architecture(**settings: object) -> ArchitectureConfig:
    config, _ = parse_config(
        {
            "version": 5,
            "project": {"root_packages": ["app"]},
            "architecture": {**_LAYERS, **settings},
        }
    )
    return config.architecture


def test_layers_import_any_library_until_third_party_is_declared() -> None:
    arch = _architecture()

    assert arch.libraries_of("domain") is None
    assert arch.module_libraries() == []


def test_a_layer_may_import_its_own_list_and_the_shared_one() -> None:
    arch = _architecture(
        third_party={
            "everywhere": ["pydantic"],
            "infra": ["sqlalchemy", "redis"],
            "app.infra.auth": ["jwt"],
        }
    )

    assert arch.libraries_of("infra") == ("pydantic", "sqlalchemy", "redis")
    assert arch.libraries_of("domain") == ("pydantic",)
    assert arch.module_libraries() == [("app.infra.auth", ("jwt",))]


def test_any_opens_one_layer() -> None:
    arch = _architecture(third_party={"infra": "any"})

    assert arch.libraries_of("infra") is None
    assert arch.libraries_of("domain") == ()


@pytest.mark.parametrize(
    ("third_party", "path", "message"),
    [
        pytest.param([], "", "expected a mapping", id="list"),
        pytest.param({"domain": "deny"}, ".domain", "config migrate", id="old-word"),
        pytest.param(
            {"domain": {"allow": ["x"]}}, ".domain", "config migrate", id="old-mapping"
        ),
        pytest.param(
            {"domain": ["not-dotted"]}, ".domain", "library names or any", id="name"
        ),
        pytest.param(
            {"everywhere": "any"}, ".everywhere", "library names$", id="any-everywhere"
        ),
        pytest.param({"app.db": "any"}, ".app.db", "library names$", id="any-module"),
        pytest.param(
            {"app.db.**": ["x"]}, ".app.db.**", "also covers the modules", id="subtree"
        ),
        pytest.param(
            {"app.d*": ["x"]}, ".app.d*", "everywhere, domain, infra", id="part-star"
        ),
        pytest.param(
            {"infa": ["x"]},
            ".infa",
            r"neither a layer nor a module .*did you mean \"?infra",
            id="misspelled-layer",
        ),
        pytest.param(
            {"everywhere": ["x"], "app.db": ["x"]},
            ".app.db",
            "already allowed everywhere",
            id="listed-twice",
        ),
        pytest.param(
            {"app.db": ["app.domain"]},
            ".app.db",
            "architecture.packages",
            id="own-package",
        ),
    ],
)
def test_an_invalid_entry_names_its_key_and_repair(
    third_party: object, path: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message) as caught:
        _architecture(third_party=third_party)

    assert [issue.path for issue in caught.value.issues] == [
        f"architecture.third_party{path}"
    ]


@pytest.mark.parametrize(
    ("settings", "path"),
    [
        ({"default_third_party": "deny"}, "architecture.default_third_party"),
        ({"importers": {"yaml": {"only": []}}}, "architecture.importers"),
    ],
)
def test_a_removed_key_points_to_the_migration(
    settings: dict[str, object], path: str
) -> None:
    with pytest.raises(ConfigError, match="smelt config migrate --write") as caught:
        _architecture(**settings)

    assert [issue.path for issue in caught.value.issues] == [path]


def test_a_layer_cannot_take_the_name_of_the_shared_entry() -> None:
    with pytest.raises(ConfigError, match="rename this layer"):
        _architecture(layers={"everywhere": []})


def test_a_project_adds_to_the_map_of_its_base(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "architecture: {third_party: {everywhere: [pydantic]}}\n",
            "smelt.yml": """
            version: 5
            extends: base.yml
            project: {root_packages: [app]}
            architecture:
              layer_root: app
              layers: {domain: []}
              third_party: {domain: [attrs]}
            """,
        },
    )

    arch = load_config(tmp_path / "smelt.yml").config.architecture

    assert arch.libraries_of("domain") == ("pydantic", "attrs")


def test_a_closed_workspace_closes_the_layers_of_its_members(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {workspace: uv}
            architecture: {third_party: {}}
            """,
            "services/api/smelt.yml": """
            architecture:
              layer_root: api
              layers: {domain: [], web: []}
            """,
            "packages/core/smelt.yml": """
            architecture:
              layer_root: core
              layers: {domain: [], store: []}
              third_party: {store: any}
            """,
        },
    )

    members = load_config(root / "smelt.yml").config.members
    api = members["services/api"].architecture
    core = members["packages/core"].architecture

    assert api is not None
    assert api.libraries_of("web") == ()
    assert core is not None
    assert core.libraries_of("store") is None
    assert core.libraries_of("domain") == ()
