from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.config.strict_yaml import load_yaml
from smelt.engine.config_migration import migrated_config, review_migration
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

_HEAD = "version: 5\nproject: {root_packages: [app]}\n"
_CURRENT_HEAD = "version: 6\nproject: {root_packages: [app]}\n"


def _migrate(tmp_path: Path, files: dict[str, str]) -> dict[str, str]:
    root = write_project(
        tmp_path,
        {"app/__init__.py": "", "app/features/__init__.py": "", **files},
    )
    path = root / "smelt.yml"
    migrated = migrated_config(path)
    review_migration(path, migrated)
    return {
        file.relative_to(root).as_posix(): entry.after
        for file, entry in migrated.items()
    }


def _third_party(text: str) -> object:
    document = load_yaml(text)
    assert isinstance(document, dict)
    return document["architecture"]["third_party"]


def _architecture(tmp_path: Path, before: str) -> str:
    after = _migrate(tmp_path, {"smelt.yml": _HEAD + textwrap.dedent(before)})
    return after["smelt.yml"].removeprefix(_CURRENT_HEAD)


def test_importers_and_layer_lists_become_one_map(tmp_path: Path) -> None:
    after = _architecture(
        tmp_path,
        """\
        architecture:
          features: {root: app.features, layer_paths: by_name}
          default_third_party: deny
          importers:
            jwt:
              only: [app.features.auth.infrastructure.jwt]
              reason: One module signs tokens.
            redis: {only: [app.platform.redis.**]}
          layers:
            domain: []
            infrastructure: [domain]
          layer_modules:
            infrastructure: [app.infrastructure, app.platform]
          third_party:
            domain: {allow: [pydantic]}
            infrastructure: {allow: [httpx, jwt, pydantic, redis]}
        """,
    )

    assert after == textwrap.dedent("""\
        architecture:
          features: app.features
          layers:
            domain: []
            infrastructure: [domain]
          layer_modules:
            infrastructure: [app.platform]
          third_party:
            everywhere: [pydantic]
            infrastructure: [httpx]
            # One module signs tokens.
            app.features.auth.infrastructure.jwt: [jwt]
            app.platform.redis: [redis]
        """)


def test_a_base_that_is_already_migrated_keeps_the_layers_closed(
    tmp_path: Path,
) -> None:
    after = _migrate(
        tmp_path,
        {
            "base.yml": "architecture: {third_party: {}}\n",
            "smelt.yml": """\
            version: 5
            extends: [base.yml]
            project: {root_packages: [app]}
            architecture:
              features: app.features
              importers:
                jwt: {only: [app.features.auth.infrastructure.jwt]}
              layers:
                domain: []
                infrastructure: [domain]
              third_party:
                domain: {allow: [pydantic]}
            """,
        },
    )

    assert _third_party(after["smelt.yml"]) == {
        "domain": ["pydantic"],
        "app.features.auth.infrastructure.jwt": ["jwt"],
    }


def test_a_migrated_workspace_root_keeps_its_members_closed(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["api"]\n',
            "base.yml": "architecture: {third_party: {}}\n",
            "smelt.yml": """\
            version: 5
            extends: [base.yml]
            project: {workspace: uv, source_roots: [src]}
            architecture:
              importers:
                redis: {only: [api.cache]}
            """,
            "api/pyproject.toml": '[project]\nname = "api"\n',
            "api/src/api/__init__.py": "",
            "api/smelt.yml": """\
            architecture:
              layer_root: api
              layers: {domain: [], web: [domain]}
              third_party:
                domain: {allow: [pydantic]}
            """,
        },
    )

    assert _third_party(after["api/smelt.yml"]) == {
        "domain": ["pydantic"],
        "api.cache": ["redis"],
    }


def test_a_comment_on_a_layer_setting_moves_to_the_new_indent(tmp_path: Path) -> None:
    after = _architecture(
        tmp_path,
        """\
        architecture:
          layer_root: app
          default_third_party: deny
          layers:
            adapters:
              may_depend_on: []
              # Adapters wrap SDKs.
              third_party: {default: allow}
        """,
    )

    assert "\n    # Adapters wrap SDKs.\n    adapters: any\n" in after


def test_a_comment_after_the_last_importer_stays_with_the_next_section(
    tmp_path: Path,
) -> None:
    after = _architecture(
        tmp_path,
        """\
        architecture:
          features: app.features
          default_third_party: deny
          layers: {domain: []}
          importers:
            jwt:
              only: [app.features.auth.jwt]
              reason: One module signs tokens.

        # How the code looks.
        style:
          future_annotations: forbid
        """,
    )

    assert after.endswith(
        "\n\n# How the code looks.\nrules:\n  typing/forbidden-future-annotations: {mode: forbid}\n"
    )


def test_an_open_default_keeps_the_other_layers_open(tmp_path: Path) -> None:
    after = _architecture(
        tmp_path,
        """\
        architecture:
          layer_root: app
          layers:
            domain: []
            adapters: [domain]
          third_party:
            domain: deny
        """,
    )

    assert after == textwrap.dedent("""\
        architecture:
          layer_root: app
          layers:
            domain: []
            adapters: [domain]
          third_party:
            adapters: any
        """)


def test_modules_with_a_shared_package_get_a_layer_root(tmp_path: Path) -> None:
    after = _architecture(
        tmp_path,
        """\
        architecture:
          layers:
            models: []
            client: [models]
            tools: [client]
          layer_modules:
            models: [app.models]
            client: [app.client]  # talks to the server
            tools: [app.extras.tools]
        """,
    )

    assert after == textwrap.dedent("""\
        architecture:
          layer_root: app
          layers:
            models: []
            client: [models]
            tools: [client]
          layer_modules:
            tools: [app.extras.tools]
        """)


_ROOT_LAYER = """\
architecture:
  features: {root: app.features, include_modules: true}
  layers:
    base: {modules: [app.base]}
    features: {modules: [app.features], may_depend_on: [base]}
    runtime: {modules: [app.runtime], may_depend_on: [base, features]}
"""


def test_a_layer_that_covers_the_features_root_keeps_its_place(tmp_path: Path) -> None:
    after = _architecture(tmp_path, _ROOT_LAYER)

    assert after == textwrap.dedent("""\
        architecture:
          features: {root: app.features, include_modules: true}
          layers:
            base: []
            features: [base]
            runtime: [base, features]
          layer_modules:
            features: [app.features]
        """)


def test_a_library_that_whole_layers_own_moves_into_their_lists(tmp_path: Path) -> None:
    before = _HEAD + textwrap.dedent("""\
        architecture:
          layer_root: app
          default_third_party: deny
          importers:
            sqlalchemy: {only: [app.store.**], reason: The store owns the database.}
          layers:
            domain: []
            store: [domain]
          third_party:
            store: {allow: [sqlalchemy]}
        """)
    root = write_project(tmp_path, {"smelt.yml": before, "app/__init__.py": ""})
    [file] = migrated_config(root / "smelt.yml").values()

    assert file.after == _CURRENT_HEAD + textwrap.dedent("""\
        architecture:
          layer_root: app
          layers:
            domain: []
            store: [domain]
          third_party:
            store: [sqlalchemy]
        """)
    assert file.notes == [
        "Removed with its importers entry: The store owns the database.",
        "Only layers list sqlalchemy now, so modules outside the layers may import "
        "them. List a library for a module to reserve it.",
        "Updated configuration to version 6.",
    ]


def test_a_workspace_hands_reservations_to_the_member_that_owns_the_module(
    tmp_path: Path,
) -> None:
    after = _migrate(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["api"]\n',
            "smelt.yml": """\
            version: 5
            project: {workspace: uv, source_roots: [src]}
            architecture:
              default_third_party: deny
              importers:
                redis: {only: [api.cache]}
            """,
            "api/pyproject.toml": '[project]\nname = "api"\n',
            "api/src/api/__init__.py": "",
            "api/smelt.yml": """\
            architecture:
              layer_root: api
              layers: {domain: []}
            """,
        },
    )

    assert "third_party: {}" in after["smelt.yml"]
    assert "importers" not in after["smelt.yml"]
    assert "    api.cache: [redis]\n" in after["api/smelt.yml"]


def test_a_reservation_skips_a_member_with_an_equally_named_data_folder(
    tmp_path: Path,
) -> None:
    after = _migrate(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["api", "bench"]\n',
            "smelt.yml": """\
            version: 5
            project: {workspace: uv, source_roots: ["."]}
            architecture:
              importers:
                opentelemetry: {only: [samples.spans]}
            """,
            "api/pyproject.toml": '[project]\nname = "api"\n',
            "api/api/__init__.py": "",
            "api/samples/movie/README.md": "",
            "api/smelt.yml": "architecture: {layer_root: api, layers: {}}\n",
            "bench/pyproject.toml": '[project]\nname = "bench"\n',
            "bench/samples/__init__.py": "",
            "bench/samples/spans.py": "",
            "bench/smelt.yml": "architecture: {layer_root: samples, layers: {}}\n",
        },
    )

    assert "samples.spans: [opentelemetry]" in after["bench/smelt.yml"]
    assert "opentelemetry" not in after["api/smelt.yml"]


@pytest.mark.parametrize(
    ("setting", "path", "message"),
    [
        pytest.param(
            "importers: {app.db: {only: [app.store]}}",
            "architecture.importers.app.db",
            r'to_package\("app.db"\)\.excluding_package\("app.db", "app.store"\)',
            id="own-module",
        ),
        pytest.param(
            "third_party: {domain: {default: allow, deny: [fastapi]}}",
            "architecture.third_party.domain",
            "has no deny list",
            id="deny-list",
        ),
    ],
)
def test_a_policy_without_an_equivalent_needs_a_decision(
    tmp_path: Path, setting: str, path: str, message: str
) -> None:
    before = f"{_HEAD}architecture:\n  layer_root: app\n  layers: {{domain: []}}\n  {setting}\n"

    with pytest.raises(ConfigError, match=message) as caught:
        _migrate(tmp_path, {"smelt.yml": before})

    assert [issue.path for issue in caught.value.issues] == [path]


def test_a_migrated_policy_stays_as_it_is(tmp_path: Path) -> None:
    current = _CURRENT_HEAD + textwrap.dedent("""\
        architecture:
          features: app.features
          layers: {domain: [], infrastructure: [domain]}
          third_party:
            everywhere: [pydantic]
            infrastructure: any
            app.features.*.infrastructure.jwt: [jwt]
        """)

    after = _migrate(tmp_path, {"smelt.yml": current})

    assert after["smelt.yml"] == current


_CENTRAL_LAYERS = """\
architecture:
  features: {root: app.features}
  layers:
    # Core of the app.
    base: {modules: [app.base]}
    events: {modules: [app.events], may_depend_on: [base]}
    service: {feature_path: service, may_depend_on: [events]}
"""


def test_a_central_layer_stays_out_of_a_feature_with_an_equally_named_file(
    tmp_path: Path,
) -> None:
    after = _migrate(
        tmp_path,
        {
            "smelt.yml": _HEAD + _CENTRAL_LAYERS,
            "app/base.py": "",
            "app/events.py": "",
            "app/features/chat/__init__.py": "",
            "app/features/chat/events.py": "",
            "app/features/chat/service.py": "",
        },
    )

    assert after["smelt.yml"].removeprefix(_CURRENT_HEAD) == textwrap.dedent("""\
        architecture:
          features: app.features
          layers:
            # Core of the app.
            base: []
            events: [base]
            service: [events]
          feature_paths:
            events: null
        """)


def test_a_central_layer_of_a_base_stays_out_of_the_features(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {
            "base.yml": _CENTRAL_LAYERS,
            "smelt.yml": _HEAD.replace("project", "extends: base.yml\nproject"),
            "app/base.py": "",
            "app/events.py": "",
            "app/features/chat/__init__.py": "",
            "app/features/chat/events.py": "",
        },
    )

    assert "feature_paths" not in after["base.yml"]
    assert after["smelt.yml"].endswith(
        "architecture:\n  feature_paths:\n    events: null\n"
    )
