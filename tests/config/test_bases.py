from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config.bases import PackageFile, is_package_reference, package_file

if TYPE_CHECKING:
    from pathlib import Path


def test_package_reference_names_a_package_and_a_file_below_it() -> None:
    assert package_file("pkg:house_policy/python/base.yml") == PackageFile(
        "house_policy", "python/base.yml"
    )


@pytest.mark.parametrize(
    "entry",
    [
        "base.yml",
        "pkg:house_policy",
        "pkg:house_policy/",
        "pkg:house_policy//base.yml",
        "pkg:house_policy/./base.yml",
        "pkg:house_policy/../base.yml",
        "pkg:house_policy/python\\base.yml",
        "pkg:house.policy/base.yml",
        "pkg:house-policy/base.yml",
        "pkg:1policy/base.yml",
    ],
)
def test_other_entries_name_no_package_file(entry: str) -> None:
    assert package_file(entry) is None


def test_a_malformed_reference_is_still_written_as_one() -> None:
    assert is_package_reference("pkg:house_policy")
    assert not is_package_reference("policy/pkg:base.yml")


def test_locate_takes_the_first_search_path_entry_that_holds_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for site in ("first", "second", "third"):
        (tmp_path / site / "house_policy").mkdir(parents=True)
    # A package directory without the file does not hide a later entry.
    (tmp_path / "second/house_policy/base.yml").write_text("", encoding="utf-8")
    (tmp_path / "third/house_policy/base.yml").write_text("", encoding="utf-8")
    for site in ("third", "second", "first"):
        monkeypatch.syspath_prepend(str(tmp_path / site))

    found = PackageFile("house_policy", "base.yml").locate()

    assert found == (tmp_path / "second/house_policy/base.yml").resolve()


def test_locate_finds_nothing_for_a_package_that_is_not_installed() -> None:
    assert PackageFile("smelt_absent_policy", "base.yml").locate() is None
