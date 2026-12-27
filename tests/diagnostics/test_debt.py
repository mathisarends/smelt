from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.diagnostics.debt import Debt, DebtEntry, fingerprint
from smelt.diagnostics.violation import Violation
from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(("scoped", "expected_groups"), [(False, 2), (True, 3)])
def test_grouped_roundtrip_keeps_duplicate_tokens_and_separate_scopes(
    tmp_path: Path, scoped: bool, expected_groups: int
) -> None:
    path = tmp_path / "debt.json"
    items = [
        {
            "fingerprints": ["same"],
            "rule": "idioms/fallback-on-falsy-value",
            "path": "app/a.py",
            "message": "default",
        },
        {
            "fingerprints": ["same"],
            "rule": "idioms/fallback-on-falsy-value",
            "path": "app/a.py",
            "message": "default",
        },
        {
            "fingerprints": ["other"],
            "rule": "layout/definition-order",
            "path": "app/a.py",
            "message": "order",
        },
    ]
    path.write_text(json.dumps({"version": 3, "violations": items}), encoding="utf-8")
    debt = Debt.load(path)
    if scoped:
        scoped_entry = DebtEntry(
            "scoped",
            "idioms/fallback-on-falsy-value",
            "app/a.py",
            "default",
            "Client.create",
        )
        debt = Debt((*debt.entries, scoped_entry))
    expected = Counter(debt.entries)
    debt.write(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 3
    assert len(data["violations"]) == expected_groups
    [duplicates] = [
        item for item in data["violations"] if item["fingerprints"] == ["same", "same"]
    ]
    assert duplicates["message"] == "default"
    assert Counter(Debt.load(path).entries) == expected
    first_write = path.read_bytes()
    Debt(tuple(reversed(debt.entries))).write(path)
    assert path.read_bytes() == first_write


def test_baseline_has_lf_line_endings_on_every_platform(tmp_path: Path) -> None:
    path = tmp_path / "debt.json"

    Debt().write(path)

    assert path.read_bytes() == (b'{\n  "version": 3,\n  "violations": []\n}\n')


@pytest.mark.parametrize(
    "group",
    [
        pytest.param(
            {"rule": "api/missing-facade-export", "fingerprints": []},
            id="empty-fingerprints",
        ),
        pytest.param(
            {"rule": "api/missing-facade-export", "fingerprints": [7]},
            id="numeric-fingerprint",
        ),
        pytest.param(
            {
                "rule": "api/missing-facade-export",
                "fingerprints": ["ok"],
                "unknown": True,
            },
            id="unknown-key",
        ),
        pytest.param(
            {"rule": "api/missing-facade-export", "fingerprint": "singular"},
            id="singular-fingerprint",
        ),
    ],
)
def test_malformed_grouped_baselines_fail_with_file_context(
    tmp_path: Path, group: dict[str, object]
) -> None:
    path = tmp_path / "debt.json"
    path.write_text(json.dumps({"version": 3, "violations": [group]}), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"debt\.json"):
        Debt.load(path)


@pytest.mark.parametrize(
    ("code", "expected_fingerprints"),
    [("api/missing-facade-export", 3), ("layout/definition-order", 2)],
)
def test_grouped_edges_detect_replacement_and_prune_without_accepting_it(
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ndebt: debt.json\n"
            + config,
            "app/__init__.py": "",
            **files,
        },
    )
    options = CheckOptions(select=(code,))
    original = check(root, options)
    debt = Debt.from_violations(original.unfiltered, snippet_reader(original.context))
    debt.write(root / "debt.json")
    data = json.loads((root / "debt.json").read_text(encoding="utf-8"))
    assert len(data["violations"]) == 1
    assert len(data["violations"][0]["fingerprints"]) == expected_fingerprints
    assert check(root, options).report.violations == ()
    write_project(root, changed)
    current = check(root, options)
    assert [finding.code for finding in current.report.violations] == [code]
    assert len(current.resolved_debt) == 1
    _, known, resolved = debt.match(current.unfiltered, snippet_reader(current.context))
    pruned = Debt.from_violations(known, snippet_reader(current.context))
    assert len(pruned.entries) == len(debt.entries) - len(resolved)
    pruned.write(root / "debt.json")
    assert [finding.code for finding in check(root, options).report.violations] == [
        code
    ]


def test_module_fanout_baseline_does_not_hide_a_replaced_dependency(
    tmp_path: Path,
) -> None:
    source = "from app.first import First\nfrom app.second import Second\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ndebt: debt.json\nrules: {complexity/excess-module-imports: {state: on, max: 1}}\n",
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
    Debt.from_violations(outcome.unfiltered, snippet_reader(outcome.context)).write(
        root / "debt.json"
    )
    assert check(root, options).report.violations == ()
    write_project(
        root,
        {
            "app/ui/client.py": source.replace(
                "second import Second", "third import Third"
            )
        },
    )
    current = check(root, options)
    [finding] = current.report.violations
    assert finding.code == "complexity/excess-module-imports"
    assert len(current.resolved_debt) == 1


def test_multiline_comprehension_baseline_does_not_hide_changed_logic(
    tmp_path: Path,
) -> None:
    source = "value = [\n    x for group in groups for x in group\n]\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ndebt: debt.json\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )
    options = CheckOptions(select=("complexity/excess-comprehension-steps",))
    outcome = check(root, options)
    Debt.from_violations(outcome.unfiltered, snippet_reader(outcome.context)).write(
        root / "debt.json"
    )
    assert check(root, options).report.violations == ()
    write_project(
        root,
        {
            "app/client.py": source.replace(
                "x for group", "convert(x) if ready else x for group"
            )
        },
    )
    [finding] = check(root, options).report.violations
    assert finding.code == "complexity/excess-comprehension-steps"
    assert finding.expected is not None
    assert "nontrivial conditional element" in finding.expected["conditions"]


def test_constructor_baseline_does_not_hide_an_added_decision(tmp_path: Path) -> None:
    source = "class Client:\n    def __init__(self, values):\n        self.values = [x for x in values]\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ndebt: debt.json\nrules: {complexity/excess-constructor-decisions: {state: on, max: 0}}\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )
    options = CheckOptions(select=("complexity/excess-constructor-decisions",))
    outcome = check(root, options)
    Debt.from_violations(outcome.unfiltered, snippet_reader(outcome.context)).write(
        root / "debt.json"
    )
    assert check(root, options).report.violations == ()
    write_project(
        root, {"app/client.py": source + "        self.other = [x for x in values]\n"}
    )
    [finding] = check(root, options).report.violations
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ndebt: debt.json\nrules: {complexity/excess-private-definitions: {state: on, max: 0}}\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )
    options = CheckOptions(select=("complexity/excess-private-definitions",))
    outcome = check(root, options)
    Debt.from_violations(outcome.unfiltered, snippet_reader(outcome.context)).write(
        root / "debt.json"
    )
    assert check(root, options).report.violations == ()
    updated = (
        source + "class _Added: pass\n"
        if change == "append"
        else source.replace("_Second", "_Added")
    )
    write_project(root, {"app/client.py": updated})
    [finding] = check(root, options).report.violations
    assert finding.code == "complexity/excess-private-definitions"
    assert finding.expected is not None
    assert "class:_Added" in finding.expected["definition_edges"]
    assert finding.expected["count"] == expected_count


def test_identical_optional_occurrences_keep_their_multiplicity(tmp_path: Path) -> None:
    source = "def create(value: str | None = None):\n    one = value or 'default'\n    one = value or 'default'\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ndebt: debt.json\n",
            "app/__init__.py": "",
            "app/item.py": source,
        },
    )
    options = CheckOptions(select=("idioms/fallback-on-falsy-value",))
    original = check(root, options)
    debt = Debt.from_violations(original.unfiltered, snippet_reader(original.context))
    debt.write(root / "debt.json")
    assert len(debt.entries) == 2
    assert len({entry.fingerprint for entry in debt.entries}) == 1
    write_project(root, {"app/item.py": source + "    one = value or 'default'\n"})
    current = check(root, options)
    assert len(current.report.violations) == 1
    assert current.report.in_debt == 2


@pytest.mark.parametrize("version", [1, 2])
def test_fingerprints_use_rule_names_and_old_debt_requires_review(
    tmp_path: Path,
    version: int,
) -> None:
    violation = Violation(
        code="architecture/forbidden-layer-dependency",
        rule="architecture/forbidden-layer-dependency",
        message="m",
        path="app/a.py",
    )
    payload = "\x1f".join([violation.rule, "app/a.py", "", "", "x = 1"])
    path = tmp_path / "debt.json"
    path.write_text(
        json.dumps(
            {
                "version": version,
                "violations": [
                    {
                        "fingerprint": "f",
                        "rule": "SMT101",
                        "path": "a.py",
                        "message": "m",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    assert (
        fingerprint(violation, "x =  1")
        == (hashlib.sha256(payload.encode()).hexdigest()[:32])
    )
    with pytest.raises(ConfigError, match="Keep a copy of this file"):
        Debt.load(path)
