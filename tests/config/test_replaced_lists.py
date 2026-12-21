from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import load_config
from smelt.config.replaced_lists import DroppedEntries
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("project", "dropped"),
    [
        pytest.param("[Base, Abstract, Impl, Api]", (), id="adds"),
        pytest.param("[Impl, Abstract, Base]", (), id="reorders"),
        pytest.param("[Base, Api]", ("Abstract", "Impl"), id="drops"),
        pytest.param("[]", ("Base", "Abstract", "Impl"), id="clears"),
        pytest.param(
            "{value: [Base], reason: Adapters are named Impl.}",
            ("Abstract", "Impl"),
            id="with-a-reason",
        ),
    ],
)
def test_a_replaced_list_names_the_inherited_entries_it_drops(
    tmp_path: Path, project: str, dropped: tuple[str, ...]
) -> None:
    write_project(
        tmp_path,
        {
            "policy/base.yml": "style: {forbidden_class_affixes: [Base, Abstract, Impl]}\n",
            "smelt.yml": f"version: 4\nextends: policy/base.yml\nproject: {{root_packages: [app]}}\nstyle: {{forbidden_class_affixes: {project}}}\n",
        },
    )

    loaded = load_config(tmp_path / "smelt.yml")

    key = "style.forbidden_class_affixes"
    expected = DroppedEntries(key, "smelt.yml", dropped, "policy/base.yml")
    assert loaded.dropped_entries() == ((expected,) if dropped else ())


@pytest.mark.parametrize(
    ("project", "dropped"),
    [
        pytest.param("{}", [("team.yml", ("misc",), "base.yml")], id="between-bases"),
        pytest.param(
            "{forbidden_names: [utils]}",
            [("team.yml", ("misc",), "base.yml"), ("smelt.yml", ("api",), "team.yml")],
            id="in-every-file",
        ),
        pytest.param("{forbidden_names: [api, utils, misc]}", [], id="restored"),
    ],
)
def test_every_file_of_the_chain_can_drop_and_restore_entries(
    tmp_path: Path, project: str, dropped: list[tuple[str, tuple[str, ...], str]]
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "style: {forbidden_names: [utils, misc]}\n",
            "team.yml": "extends: base.yml\nstyle: {forbidden_names: [utils, api]}\n",
            "smelt.yml": f"version: 4\nextends: team.yml\nproject: {{root_packages: [app]}}\nstyle: {project}\n",
        },
    )

    found = load_config(tmp_path / "smelt.yml").dropped_entries()

    assert {item.key for item in found} <= {"style.forbidden_names"}
    assert [(item.file, item.entries, item.base) for item in found] == dropped


def test_a_list_that_no_longer_exists_drops_nothing(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "style: {forbidden_class_affixes: [Base, Impl]}\n",
            "team.yml": "extends: base.yml\nstyle: {forbidden_class_affixes: [Base]}\n",
            "smelt.yml": "version: 4\nextends: team.yml\nproject: {root_packages: [app]}\nstyle: {forbidden_class_affixes: null}\n",
        },
    )

    assert load_config(tmp_path / "smelt.yml").dropped_entries() == ()


def test_dropped_entries_name_the_installed_base_and_nested_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = "architecture: {layers: {app: {modules: [app], third_party: {deny: [jinja2, flask]}}}}\nignore: [{rule: docs, paths: [notes/**]}]\n"
    write_project(tmp_path / "site", {"house_policy/base.yml": base})
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    policy = "version: 3\nextends: pkg:house_policy/base.yml\nproject: {root_packages: [app]}\narchitecture: {layers: {app: {third_party: {deny: [flask]}}}}\nignore: []\n"
    write_project(tmp_path / "project", {"smelt.yml": policy})

    found = load_config(tmp_path / "project/smelt.yml").dropped_entries()

    assert [item.summary() for item in found] == [
        "architecture.layers.app.third_party.deny in smelt.yml drops jinja2 from pkg:house_policy/base.yml",
        'ignore in smelt.yml drops {"rule": "docs", "paths": ["notes/**"]} from pkg:house_policy/base.yml',
    ]
    assert found[1].to_json() == {
        "key": "ignore",
        "file": "smelt.yml",
        "entries": [{"rule": "docs", "paths": ["notes/**"]}],
        "base": "pkg:house_policy/base.yml",
    }
