from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig

BASE = """\
style:
  forbidden_names: [utils, helpers]
  forbidden_class_affixes: {value: [Base, Impl], reason: House rule.}
  dataclass_options: [frozen]
architecture: {import_graph: {cycles: [modules]}}
"""
PROJECT = "version: 5\nextends: [base.yml]\nproject: {root_packages: [app]}\n"


def _load(root: Path, project: str, **bases: str) -> LoadedConfig:
    files = {f"{name}.yml": text for name, text in {"base": BASE, **bases}.items()}
    write_project(root, {**files, "smelt.yml": project, "app/__init__.py": ""})
    return load_config(root / "smelt.yml")


def _sources(loaded: LoadedConfig, key: str) -> dict[str, str]:
    [found] = [item for item in loaded.extended_lists() if item.key == key]
    return {item.entry: item.file for item in found.entries}


def test_extend_adds_new_entries_after_the_inherited_ones(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path,
        PROJECT
        + "style: {forbidden_names: {extend: [helpers, manager, manager]}}\n"
        + "architecture: {import_graph: {cycles: {extend: [layers, modules]}}}\n",
    )

    assert loaded.config.style.forbidden_names == ("utils", "helpers", "manager")
    assert loaded.config.architecture.import_graph.cycles == ("modules", "layers")
    assert loaded.dropped_entries() == ()


def test_a_project_adds_its_pages_to_the_permitted_documents(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path,
        PROJECT + "docs: {allow: {extend: [docs/quickstart.md]}}\n",
        base=BASE + "docs: {allow: [README.md]}\n",
    )

    assert loaded.config.docs.allow == ("README.md", "docs/quickstart.md")


def test_each_entry_names_the_file_that_declared_it_first(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path,
        PROJECT.replace("base.yml", "team.yml")
        + "style: {forbidden_names: {extend: [utils, api, manager]}}\n",
        team="extends: base.yml\nstyle: {forbidden_names: {extend: [api]}}\n",
    )

    assert _sources(loaded, "style.forbidden_names") == {
        "utils": "base.yml",
        "helpers": "base.yml",
        "api": "team.yml",
        "manager": "smelt.yml",
    }
    [extended] = loaded.extended_lists()
    assert extended.summary() == (
        "style.forbidden_names extends base.yml with api from team.yml; "
        "manager from smelt.yml"
    )


def test_a_list_that_only_repeats_its_base_is_not_an_extension(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path, PROJECT + "style: {forbidden_names: {extend: [helpers]}}\n"
    )

    assert loaded.config.style.forbidden_names == ("utils", "helpers")
    assert loaded.extended_lists() == ()
    source = loaded.source_for("style.forbidden_names")
    assert loaded.display_source(source) == "base.yml"


@pytest.mark.parametrize(
    ("extension", "reason", "file"),
    [
        pytest.param("{extend: [Api]}", "House rule.", "base.yml", id="inherited"),
        pytest.param(
            "{extend: [Api], reason: The API uses it.}",
            "The API uses it.",
            "smelt.yml",
            id="own",
        ),
    ],
)
def test_an_extended_option_keeps_its_reason_unless_the_file_gives_one(
    tmp_path: Path, extension: str, reason: str, file: str
) -> None:
    loaded = _load(
        tmp_path, PROJECT + f"style: {{forbidden_class_affixes: {extension}}}\n"
    )

    style = loaded.config.style
    assert style.forbidden_class_affixes == ("Base", "Impl", "Api")
    assert style.reasons == {"forbidden_class_affixes": reason}
    source = loaded.source_for("style.forbidden_class_affixes.reason")
    assert loaded.display_source(source) == file
    assert _sources(loaded, "style.forbidden_class_affixes") == {
        "Base": "base.yml",
        "Impl": "base.yml",
        "Api": "smelt.yml",
    }


@pytest.mark.parametrize(
    ("project", "reason"),
    [
        pytest.param("dataclass_options: {extend: [slots]}", "Old.", id="inherited"),
        pytest.param(
            "dataclass_options: {extend: [slots], reason: New.}", "New.", id="inline"
        ),
        pytest.param(
            "dataclass_options: {extend: [slots]}, reasons: {dataclass_options: New.}",
            "New.",
            id="separate",
        ),
    ],
)
def test_an_extension_reads_the_separate_reasons_of_a_base(
    tmp_path: Path, project: str, reason: str
) -> None:
    loaded = _load(
        tmp_path,
        PROJECT + f"style: {{{project}}}\n",
        base="style: {dataclass_options: [frozen], reasons: {dataclass_options: Old.}}\n",
    )

    assert loaded.config.style.dataclass_options == ("frozen", "slots")
    assert loaded.config.style.reasons == {"dataclass_options": reason}


def test_a_later_base_extends_the_bases_listed_before_it(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path,
        PROJECT.replace("[base.yml]", "[base.yml, team.yml]"),
        team="style: {forbidden_names: {extend: [api]}}\n",
    )

    assert loaded.config.style.forbidden_names == ("utils", "helpers", "api")


def test_a_plain_list_replaces_an_extended_one(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path,
        PROJECT.replace("base.yml", "team.yml") + "style: {forbidden_names: [api]}\n",
        team="extends: base.yml\nstyle: {forbidden_names: {extend: [api]}}\n",
    )

    assert loaded.config.style.forbidden_names == ("api",)
    assert loaded.extended_lists() == ()
    [dropped] = loaded.dropped_entries()
    assert dropped.entries == ("utils", "helpers")


def test_an_extension_can_restore_a_dropped_entry(tmp_path: Path) -> None:
    loaded = _load(
        tmp_path,
        PROJECT.replace("base.yml", "team.yml")
        + "style: {forbidden_names: {extend: [helpers]}}\n",
        team="extends: base.yml\nstyle: {forbidden_names: [utils]}\n",
    )

    assert loaded.config.style.forbidden_names == ("utils", "helpers")
    assert loaded.dropped_entries() == ()


@pytest.mark.parametrize(
    ("option", "message"),
    [
        pytest.param(
            "tests: {forbidden_mock_paths: {extend: [tests/unit/**]}}",
            "tests.forbidden_mock_paths: extend adds to the list of a base, but no "
            "base sets tests.forbidden_mock_paths; write a plain list, or add the "
            "base that sets it to extends",
            id="no-inherited-list",
        ),
        pytest.param(
            "style: {forbiden_names: {extend: [api]}}",
            'style.forbiden_names: unknown key "forbiden_names" '
            '(did you mean "forbidden_names"?)',
            id="misspelled-option",
        ),
        pytest.param(
            "style: {forbidden_names: {extend: []}}",
            "style.forbidden_names: extend must be a non-empty list of strings",
            id="empty",
        ),
        pytest.param(
            "style: {forbidden_names: {extend: api}}",
            "style.forbidden_names: extend must be a non-empty list of strings",
            id="no-list",
        ),
        pytest.param(
            "style: {forbidden_names: {extend: [api], reason: Ours.}}",
            "style.forbidden_names: extend must be the only key",
            id="reason-without-support",
        ),
        pytest.param(
            "style: {forbidden_class_affixes: {extend: [Api], value: [Impl]}}",
            "style.forbidden_class_affixes: only a reason can stand beside extend",
            id="value-and-extend",
        ),
        pytest.param(
            "ignore: {extend: [{rule: docs, paths: [a.md], reason: Imported.}]}",
            "ignore: extend works only for ",
            id="exceptions",
        ),
        pytest.param(
            "overrides: [{match: app, style: {dataclass_options: {extend: [slots]}}}]",
            "overrides[0].style.dataclass_options: extend works only for ",
            id="package-override",
        ),
    ],
)
def test_an_invalid_extension_names_the_repair(
    tmp_path: Path, option: str, message: str
) -> None:
    ignored = "ignore: [{rule: docs, paths: [b.md], reason: Shared.}]\n"

    with pytest.raises(ConfigError) as error:
        _load(tmp_path, f"{PROJECT}{option}\n", base=BASE + ignored)

    assert error.value.source == "smelt.yml"
    [issue] = error.value.issues
    assert f"{issue.path}: {issue.message}".startswith(message)


def test_a_workspace_member_writes_complete_lists(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {workspace: uv}\n"
            "style: {dataclass_options: [frozen]}\n",
            "pyproject.toml": "[tool.uv.workspace]\nmembers = ['packages/*']\n",
            "packages/a/pyproject.toml": "[project]\nname = 'a'\nversion = '0'\n",
            "packages/a/smelt.yml": "style: {dataclass_options: {extend: [slots]}}\n",
            "packages/a/src/a/__init__.py": "",
        },
    )

    with pytest.raises(
        ConfigError, match=r"style\.dataclass_options: extend works only for"
    ) as error:
        load_config(tmp_path / "smelt.yml")

    assert error.value.source == "packages/a/smelt.yml"
