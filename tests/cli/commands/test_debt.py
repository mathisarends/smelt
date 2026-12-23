from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from smelt.diagnostics.debt import Debt, DebtEntry
from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import FIXTURES, check, write_project

if TYPE_CHECKING:
    from pathlib import Path


def _member_debt_project(tmp_path: Path) -> Path:
    root = shutil.copytree(FIXTURES / "uv_workspace", tmp_path, dirs_exist_ok=True)
    return write_project(
        root,
        {
            "packages/core/src/core/infra/db.py": "DB = 1\n",
            "packages/core/src/core/domain/task.py": "from core.infra.db import DB\ndef run():\n    return DB\n",
            "services/api/src/api/features/orders/domain/bad.py": "from api.features.orders.application.service import serve\n",
        },
    )


def test_member_debt_records_only_its_findings_and_prunes_without_accepting_new(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _member_debt_project(tmp_path)
    api_debt = root / "services/api/.smelt/debt.json"
    before_api = api_debt.read_bytes()
    monkeypatch.chdir(root / "packages/core")

    assert main(["debt"]) == 0
    assert capsys.readouterr().err == ""
    assert api_debt.read_bytes() == before_api
    [entry] = Debt.load(root / "packages/core/.smelt/debt.json").entries
    assert entry.path == "packages/core/src/core/domain/task.py"
    report = check(root).report
    assert report.in_debt == 1
    assert [(v.member, v.path) for v in report.violations] == [
        ("services/api", "services/api/src/api/features/orders/domain/bad.py"),
    ]

    write_project(
        root,
        {
            "packages/core/src/core/domain/task.py": "def run():\n    return 1\n",
            "packages/core/src/core/domain/new.py": "from core.infra.db import DB\n",
        },
    )
    assert main(["debt", "--prune"]) == 0
    assert "Removed 1 resolved entry" in capsys.readouterr().out
    assert Debt.load(root / "packages/core/.smelt/debt.json").entries == ()
    paths = [v.path for v in check(root).report.violations]
    assert "packages/core/src/core/domain/new.py" in paths


def test_workspace_debt_and_show_use_separate_member_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _member_debt_project(tmp_path)
    monkeypatch.chdir(root)

    assert main(["debt"]) == 0
    assert capsys.readouterr().err == ""
    assert check(root).report.in_debt == 2
    assert check(root).report.violations == ()
    assert main(["debt", "--show", "--format", "json"]) == 0
    stored = json.loads(capsys.readouterr().out)
    assert set(stored["files"]) == {
        "packages/core/.smelt/debt.json",
        "services/api/.smelt/debt.json",
        ".smelt/debt.json",
    }
    for member in ("packages/core", "services/api"):
        assert all(
            (entry.path or "").startswith(member + "/")
            for entry in Debt.load(root / member / ".smelt/debt.json").entries
        )
    monkeypatch.chdir(root / "packages/core")
    before = (root / "packages/core/.smelt/debt.json").read_bytes()
    assert main(["debt", "--show", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["violations"]) == 1
    assert (root / "packages/core/.smelt/debt.json").read_bytes() == before


def test_a_member_debt_file_cannot_accept_another_members_finding(
    tmp_path: Path,
) -> None:
    root = _member_debt_project(tmp_path)
    outcome = check(root)

    Debt.from_violations(outcome.unfiltered, snippet_reader(outcome.context)).write(
        root / "packages/core/.smelt/debt.json"
    )

    found = check(root).report

    assert found.in_debt == 1
    assert [v.member for v in found.violations] == ["services/api"]


def test_prune_without_member_debt_does_not_create_a_new_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _member_debt_project(tmp_path)
    member_config = root / "packages/core/smelt.yml"
    member_config.write_text(
        member_config.read_text(encoding="utf-8").replace(
            "debt: .smelt/debt.json\n", ""
        ),
        encoding="utf-8",
    )
    before = member_config.read_bytes()
    monkeypatch.chdir(root / "packages/core")

    assert main(["debt", "--prune"]) == 0
    assert capsys.readouterr().err == ""
    assert member_config.read_bytes() == before


def test_recording_groups_importers_and_pruning_preserves_only_accepted_edges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
            "architecture:\n  packages:\n    api: {match: app.api, min_importers_to_export: 2}\n"
            "rules: {api/missing-facade-export: warning, architecture/import-cycle: off}\ndebt: debt.json\n",
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/api/item.py": "class Item: pass\n",
            **{
                f"app/{name}.py": "from app.api.item import Item\n"
                for name in ("a", "b", "c")
            },
        },
    )
    monkeypatch.chdir(root)
    assert main(["debt"]) == 0
    assert "1 violation, 3 matching entries" in capsys.readouterr().out
    path = root / "debt.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["violations"]) == 1
    assert len(data["violations"][0]["fingerprints"]) == 3
    baseline = Debt.load(path)
    dormant = DebtEntry(
        "inactive", "architecture/import-cycle", "app/old.py", "old cycle"
    )
    Debt((*baseline.entries, dormant)).write(path)
    write_project(root, {"app/b.py": "", "app/d.py": "from app.api.item import Item\n"})
    assert main(["debt", "--prune"]) == 0
    output = capsys.readouterr()
    assert not output.err
    assert "Removed 1 resolved entry" in output.out
    pruned = Debt.load(path)
    assert len(pruned.entries) == 3
    assert dormant in pruned.entries
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 3
    [finding] = check(
        root, CheckOptions(select=("api/missing-facade-export",))
    ).report.violations
    assert finding.code == "api/missing-facade-export"


def test_show_filters_stored_debt_without_analyzing_or_rewriting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\ndebt: debt.json\n",
            "app/broken.py": "def (\n",
        },
    )
    entries = [
        DebtEntry(
            "a",
            "api/missing-facade-export",
            "app/api/item.py",
            "export Item",
            "app.api.item.Item",
        ),
        DebtEntry(
            "b",
            "api/missing-facade-export",
            "app/api/item.py",
            "export Item",
            "app.api.item.Item",
        ),
        DebtEntry("c", "layout/definition-order", "app/other.py", "order definitions"),
    ]
    path = root / "debt.json"
    Debt(tuple(entries)).write(path)
    original = path.read_bytes()
    monkeypatch.chdir(root)
    assert main(["debt", "--show", "app/api"]) == 0
    output = capsys.readouterr()
    assert not output.err
    assert "1 group, 2 matching entries" in output.out
    assert "api/missing-facade-export app/api/item.py" in output.out
    assert "export Item" in output.out
    assert "layout/definition-order" not in output.out
    assert '"fingerprints"' not in output.out
    assert main(["debt", "--show", "app/api/item.py", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["version"] == 3
    assert data["violations"][0]["fingerprints"] == ["a", "b"]
    monkeypatch.chdir(root / "app")
    assert main(["debt", "--show", "api", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == data
    assert path.read_bytes() == original
    assert not (root / ".smelt_cache").exists()


def test_show_missing_baseline_is_empty_and_does_not_enable_debt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = "version: 3\nproject: {root_packages: [app]}\n"
    write_project(tmp_path, {"smelt.yml": config})
    monkeypatch.chdir(tmp_path)
    assert main(["debt", "--show", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"version": 3, "violations": []}
    assert (tmp_path / "smelt.yml").read_text(encoding="utf-8") == config
    assert not (tmp_path / ".smelt").exists()


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["--show", "--prune"], id="show-with-prune"),
        pytest.param(["app"], id="positional-path"),
        pytest.param(["--format", "json"], id="unsupported-format"),
    ],
)
def test_invalid_inspection_arguments_never_write_debt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> None:
    write_project(
        tmp_path, {"smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"}
    )
    monkeypatch.chdir(tmp_path)
    assert main(["debt", *args]) == 2
    output = capsys.readouterr()
    assert output.err or json.loads(output.out)["status"] == "error"
    assert not (tmp_path / ".smelt").exists()


_SIX_PARAMETERS = "def handle(a, b, c, d, e, f):\n    return a\n"


def test_replacing_a_baseline_lists_new_and_resolved_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: error}\n"
            ),
            "app/__init__.py": "",
            "app/a.py": _SIX_PARAMETERS,
            "app/c.py": _SIX_PARAMETERS,
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["debt"]) == 0
    assert capsys.readouterr().out.splitlines()[:2] == [
        "Wrote .smelt/debt.json (2 violations, 2 matching entries)",
        "  2 complexity/excess-positional-parameters",
    ]

    write_project(tmp_path, {"app/a.py": "", "app/b.py": _SIX_PARAMETERS})
    assert main(["debt"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Wrote .smelt/debt.json (2 violations, 2 matching entries)",
        "  + complexity/excess-positional-parameters app/b.py",
        "  - complexity/excess-positional-parameters app/a.py",
    ]

    assert main(["debt"]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == ["  No new or resolved entries."]


def test_a_member_without_findings_gets_no_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    member = "version: 3\n"
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["one", "two"]\n',
            "smelt.yml": (
                "version: 3\nproject: {workspace: uv, source_roots: [src]}\n"
                "rules: {complexity/excess-positional-parameters: error}\n"
                "debt: .smelt/debt.json\n"
            ),
            "one/pyproject.toml": '[project]\nname = "one"\n',
            "one/smelt.yml": member,
            "one/src/one/__init__.py": _SIX_PARAMETERS,
            "two/pyproject.toml": '[project]\nname = "two"\n',
            "two/smelt.yml": member,
            "two/src/two/__init__.py": "",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["debt"]) == 0

    output = capsys.readouterr().out
    assert "Skipped two: no findings to record" in output
    assert not (tmp_path / "two/.smelt").exists()
    assert (tmp_path / "two/smelt.yml").read_text(encoding="utf-8") == member
    [entry] = Debt.load(tmp_path / "one/.smelt/debt.json").entries
    assert entry.path == "one/src/one/__init__.py"
    assert "debt: .smelt/debt.json" in (tmp_path / "one/smelt.yml").read_text(
        encoding="utf-8"
    )


def test_a_member_baseline_that_becomes_empty_is_still_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _member_debt_project(tmp_path)
    write_project(
        root,
        {
            "packages/core/src/core/domain/task.py": "def run():\n    return 1\n",
        },
    )
    monkeypatch.chdir(root / "packages/core")

    assert main(["debt"]) == 0

    assert Debt.load(root / "packages/core/.smelt/debt.json").entries == ()
    assert "Skipped" not in capsys.readouterr().out
