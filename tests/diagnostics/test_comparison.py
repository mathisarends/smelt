from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import check, comparison_keys, introduced, write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("code", "expected_fingerprints"),
    [("api/missing-facade-export", 3), ("layout/definition-order", 2)],
)
def test_grouped_edges_detect_replacement_in_a_group(
    tmp_path: Path, code: str, expected_fingerprints: int
) -> None:
    if code == "api/missing-facade-export":
        config = "architecture:\n  packages:\n    api: {match: app.api, min_importers_to_export: 2}\n"
        files = {
            "app/api/__init__.py": "",
            "app/api/item.py": "class Item: pass\n",
            **{
                f"app/{name}.py": "from app.api.item import Item\n"
                for name in ("a", "b", "c")
            },
        }
        changed = {"app/b.py": "", "app/d.py": "from app.api.item import Item\n"}
    else:
        config = "overrides:\n  order: {match: app, rules: {layout/definition-order: on}, style: {ordering: {}}}\n"
        files = {
            "app/item.py": "def _helper(): pass\ndef first(): pass\ndef second(): pass\n"
        }
        changed = {
            "app/item.py": "def _helper(): pass\ndef first(): pass\ndef third(): pass\n"
        }
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n" + config,
            "app/__init__.py": "",
            **files,
        },
    )
    options = CheckOptions(select=(code,))
    original = check(root, options)
    baseline = comparison_keys(
        original.report.violations, snippet_reader(original.context)
    )
    assert len(baseline) == expected_fingerprints
    assert not introduced(baseline, original)
    write_project(root, changed)
    current = introduced(baseline, check(root, options))
    assert [finding.code for finding in current] == [code]


def test_module_fanout_baseline_does_not_hide_a_replaced_dependency(
    tmp_path: Path,
) -> None:
    source = "from app.first import First\nfrom app.second import Second\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {complexity/excess-module-imports: {state: on, max: 1}}\n",
            "app/__init__.py": "",
            "app/ui/__init__.py": "",
            "app/ui/client.py": source,
            "app/first.py": "First = 1\n",
            "app/second.py": "Second = 1\n",
            "app/third.py": "Third = 1\n",
        },
    )
    options = CheckOptions(select=("complexity/excess-module-imports",))
    outcome = check(root, options)
    baseline = comparison_keys(
        outcome.report.violations, snippet_reader(outcome.context)
    )
    assert not introduced(baseline, check(root, options))
    write_project(
        root,
        {
            "app/ui/client.py": source.replace(
                "second import Second", "third import Third"
            )
        },
    )
    current = check(root, options)
    [finding] = introduced(baseline, current)
    assert finding.code == "complexity/excess-module-imports"


def test_multiline_comprehension_baseline_does_not_hide_changed_logic(
    tmp_path: Path,
) -> None:
    source = "value = [\n    x for group in groups for x in group\n]\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )
    options = CheckOptions(select=("complexity/excess-comprehension-steps",))
    outcome = check(root, options)
    baseline = comparison_keys(
        outcome.report.violations, snippet_reader(outcome.context)
    )
    assert not introduced(baseline, check(root, options))
    write_project(
        root,
        {
            "app/client.py": source.replace(
                "x for group", "convert(x) if ready else x for group"
            )
        },
    )
    [finding] = introduced(baseline, check(root, options))
    assert finding.code == "complexity/excess-comprehension-steps"
    assert finding.expected is not None
    assert "nontrivial conditional element" in finding.expected["conditions"]


def test_constructor_baseline_does_not_hide_an_added_decision(tmp_path: Path) -> None:
    source = "class Client:\n    def __init__(self, values):\n        self.values = [x for x in values]\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {complexity/excess-constructor-decisions: {state: on, max: 0}}\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )
    options = CheckOptions(select=("complexity/excess-constructor-decisions",))
    outcome = check(root, options)
    baseline = comparison_keys(
        outcome.report.violations, snippet_reader(outcome.context)
    )
    assert not introduced(baseline, check(root, options))
    write_project(
        root, {"app/client.py": source + "        self.other = [x for x in values]\n"}
    )
    [finding] = introduced(baseline, check(root, options))
    assert finding.code == "complexity/excess-constructor-decisions"
    assert finding.expected is not None
    assert finding.expected["count"] == 2


@pytest.mark.parametrize(("change", "expected_count"), [("append", 3), ("replace", 2)])
def test_private_definition_baseline_does_not_hide_new_names(
    tmp_path: Path, change: str, expected_count: int
) -> None:
    source = "class _First: pass\nclass _Second: pass\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {complexity/excess-private-definitions: {state: on, max: 0}}\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )
    options = CheckOptions(select=("complexity/excess-private-definitions",))
    outcome = check(root, options)
    baseline = comparison_keys(
        outcome.report.violations, snippet_reader(outcome.context)
    )
    assert not introduced(baseline, check(root, options))
    updated = (
        source + "class _Added: pass\n"
        if change == "append"
        else source.replace("_Second", "_Added")
    )
    write_project(root, {"app/client.py": updated})
    [finding] = introduced(baseline, check(root, options))
    assert finding.code == "complexity/excess-private-definitions"
    assert finding.expected is not None
    assert "class:_Added" in finding.expected["definition_edges"]
    assert finding.expected["count"] == expected_count


def test_identical_optional_occurrences_keep_their_multiplicity(tmp_path: Path) -> None:
    source = "def create(value: str | None = None):\n    one = value or 'default'\n    one = value or 'default'\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/item.py": source,
        },
    )
    options = CheckOptions(select=("idioms/fallback-on-falsy-value",))
    original = check(root, options)
    baseline = comparison_keys(
        original.report.violations, snippet_reader(original.context)
    )
    assert len(baseline) == 2
    assert len(set(baseline)) == 1
    write_project(root, {"app/item.py": source + "    one = value or 'default'\n"})
    current = check(root, options)
    assert len(introduced(baseline, current)) == 1
