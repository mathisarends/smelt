from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt import __version__
from smelt.config import ConfigError
from smelt.config.base_versions import collapse_installed
from smelt.config.errors import ConfigIssue
from smelt.config.loader import load_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

_PROJECT = "version: 3\nextends: [{base}]\nproject: {{root_packages: [app]}}\n"


def _installed_policy(root: Path, monkeypatch: pytest.MonkeyPatch, base: str) -> Path:
    """A project extending ``pkg:house_policy/base.yml`` of house-policy 1.2.0."""
    write_project(
        root,
        {
            "site/house_policy/base.yml": base,
            "site/house_policy-1.2.0.dist-info/METADATA": (
                "Metadata-Version: 2.1\nName: house-policy\nVersion: 1.2.0\n"
            ),
            "site/house_policy-1.2.0.dist-info/top_level.txt": "house_policy\n",
            "project/smelt.yml": _PROJECT.format(base="pkg:house_policy/base.yml"),
            "project/app/__init__.py": "",
        },
    )
    monkeypatch.syspath_prepend(str(root / "site"))
    return root / "project/smelt.yml"


def _issues(config: Path) -> list[str]:
    with pytest.raises(ConfigError) as caught:
        load_config(config)
    return [str(issue) for issue in caught.value.issues]


def test_an_installed_base_of_an_earlier_version_names_its_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _installed_policy(
        tmp_path, monkeypatch, "version: 2\nrules: {CPX003: error}\n"
    )

    [issue] = _issues(config)

    assert issue.startswith(
        "extends: pkg:house_policy/base.yml from house-policy 1.2.0 uses version 2, "
        f"which smelt {__version__} no longer reads; upgrade the package together "
        "with smelt-cli (smelt config migrate does not change installed packages)"
    )


def test_an_installed_base_newer_than_this_release_asks_for_a_newer_smelt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _installed_policy(tmp_path, monkeypatch, "version: 5\n")

    [issue] = _issues(config)

    assert issue.startswith(
        "extends: pkg:house_policy/base.yml from house-policy 1.2.0 uses version 5, "
        f"which smelt {__version__} cannot read; upgrade smelt-cli together with "
        "the package"
    )


def test_a_local_base_newer_than_this_release_asks_for_a_newer_smelt(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "policy/base.yml": "version: 5\n",
            "smelt.yml": _PROJECT.format(base="policy/base.yml"),
            "app/__init__.py": "",
        },
    )

    [issue] = _issues(tmp_path / "smelt.yml")

    assert issue.startswith(
        f"extends: policy/base.yml uses version 5, which smelt {__version__} "
        "cannot read; upgrade smelt-cli;"
    )


def test_bases_of_the_current_version_or_without_one_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _installed_policy(tmp_path, monkeypatch, "version: 3\n")
    write_project(tmp_path, {"project/local.yml": "rules: {}\n"})
    config.write_text(
        _PROJECT.format(base="pkg:house_policy/base.yml, local.yml"), encoding="utf-8"
    )

    assert list(load_config(config).package_labels.values()) == [
        "pkg:house_policy/base.yml"
    ]


def test_settings_an_earlier_smelt_wrote_collapse_per_installed_base() -> None:
    installed = "/site/house_policy/base.yml"
    labels = {installed: "pkg:house_policy_absent/base.yml"}
    retired = 'unknown rule "{}"; renamed to "x"; run `smelt config migrate`'
    issues = [
        ConfigIssue("rules.CPX003", retired.format("CPX003"), installed),
        ConfigIssue("rules.IDM001", retired.format("IDM001"), installed),
        ConfigIssue("rules.CPX004", retired.format("CPX004"), "smelt.yml"),
        ConfigIssue("rules.typo", 'unknown rule "typo"', installed),
    ]

    collapsed = collapse_installed(issues, labels)

    assert [issue.path for issue in collapsed] == [
        "extends",
        "rules.CPX004",
        "rules.typo",
    ]
    assert collapsed[0].message.startswith(
        "pkg:house_policy_absent/base.yml uses former settings "
        "(rules.CPX003, rules.IDM001), which smelt"
    )
