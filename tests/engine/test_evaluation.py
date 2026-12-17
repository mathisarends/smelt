from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from smelt.engine.evaluation import (
    EvaluationOptions,
    evaluate,
)
from tests.helpers import write_project


def _fake_smelt(root: Path, body: str) -> Path:
    """A package whose ``smelt.cli.main`` runs ``body`` instead of an analysis."""
    write_project(
        root,
        {"smelt/__init__.py": "", "smelt/cli.py": f"def main(args):\n{body}"},
    )
    return root


def _printing(report: dict[str, Any]) -> str:
    return f"    print({json.dumps(json.dumps(report))})\n    return 1\n"


def _policy(root: Path) -> Path:
    write_project(
        root,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}",
            "app/__init__.py": "",
        },
    )
    return root / "smelt.yml"


def test_comparison_retains_multiplicity_and_changed_evidence(tmp_path: Path) -> None:
    original: dict[str, Any] = {
        "rule": "tests/string-patch-target",
        "path": "tests/test_run.py",
        "line": 3,
        "expected": {"operation": "unittest.mock.patch"},
    }
    revised = {**original, "expected": {**original["expected"], "provenance": "import"}}
    before = {"status": "failed", "violations": [original, original]}
    after = {"status": "failed", "violations": [revised]}

    result = evaluate(
        EvaluationOptions(
            config=_policy(tmp_path),
            baseline=_fake_smelt(tmp_path / "baseline", _printing(before)),
            candidate=_fake_smelt(tmp_path / "candidate", _printing(after)),
            reports=tmp_path / "reports",
        )
    )

    comparison = result["comparison"]
    assert comparison["before"] == {"tests/string-patch-target": 2}
    assert comparison["after"] == {"tests/string-patch-target": 1}
    assert comparison["removed"] == [original]
    assert comparison["added"] == []
    assert comparison["updated"] == [{"before": original, "after": revised}]


def test_execution_deadline_is_independent_of_the_child_clock(tmp_path: Path) -> None:
    sleeping = "    import time\n    time.monotonic = lambda: 0\n    time.sleep(20)\n"

    result = evaluate(
        EvaluationOptions(
            config=_policy(tmp_path),
            baseline=_fake_smelt(tmp_path / "baseline", sleeping),
            candidate=_fake_smelt(
                tmp_path / "candidate",
                _printing({"status": "passed", "violations": []}),
            ),
            reports=tmp_path / "reports",
            timeout_seconds=0.5,
        )
    )

    assert result["analysis"]["baseline"]["error"] == "process-timeout"
    assert result["analysis"]["baseline"]["exit"] is None
    assert result["status"] == "error"


@pytest.mark.parametrize(
    ("test_source", "status", "exit_code"),
    [
        ("def test_run():\n    assert 1 == 1", "complete", 0),
        ("def test_run():\n    assert 1 == 2", "tests-failed", 1),
        ("raise RuntimeError('collection failure')", "error", 2),
    ],
)
def test_real_comparison_and_explicit_pytest_targets(
    tmp_path: Path, test_source: str, status: str, exit_code: int
) -> None:
    project = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/missing-outcome-check: warning\n",
            "app/__init__.py": "",
            "tests/test_run.py": test_source,
        },
    )
    package = Path(__file__).resolve().parents[2]
    result = evaluate(
        EvaluationOptions(
            config=project / "smelt.yml",
            baseline=package,
            candidate=package,
            reports=tmp_path / "reports",
            pytest_targets=("tests/test_run.py",),
        )
    )
    assert result["status"] == status
    assert result["policy_unchanged"]
    assert result["comparison"]["added"] == result["comparison"]["removed"] == []
    assert result["pytest"]["executed"]
    assert result["exit_code"] == exit_code
    assert (
        json.loads((tmp_path / "reports/evaluation.json").read_text())["exit_code"]
        == exit_code
    )


def test_invalid_baseline_still_runs_candidate_and_never_executes_tests(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}",
            "app/__init__.py": "",
            "broken/smelt/__init__.py": "",
            "broken/smelt/cli.py": "def main(args):\n    print('invalid json')\n    return 0",
            "tests/test_run.py": "raise RuntimeError('must not execute')",
        },
    )
    result = evaluate(
        EvaluationOptions(
            config=tmp_path / "smelt.yml",
            baseline=tmp_path / "broken",
            candidate=Path(__file__).resolve().parents[2],
            reports=tmp_path / "reports",
            pytest_targets=("tests/test_run.py",),
        )
    )
    assert result["status"] == "error"
    assert result["analysis"]["baseline"]["error"] == "invalid-json"
    assert result["analysis"]["candidate"]["exit"] == 0
    assert result["pytest"] == {"executed": False}
    assert result["comparison"] is None


def test_missing_baseline_cannot_fall_back_to_the_installed_candidate(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}",
            "app/__init__.py": "",
        },
    )
    result = evaluate(
        EvaluationOptions(
            config=tmp_path / "smelt.yml",
            baseline=tmp_path / "missing",
            candidate=Path(__file__).resolve().parents[2],
            reports=tmp_path / "reports",
        )
    )
    assert result["status"] == "error"
    assert "missing Smelt package" in result["analysis"]["baseline"]["stderr"]
    assert result["analysis"]["candidate"]["exit"] == 0
    assert (
        json.loads((tmp_path / "reports/baseline.json").read_text())["status"]
        == "error"
    )


def test_comparison_rejects_changes_to_an_inherited_policy(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {architecture/import-cycle: warning}\n",
            "smelt.yml": "extends: base.yml\n",
            "app/__init__.py": "",
            "baseline/smelt/__init__.py": "",
            "baseline/smelt/cli.py": """
            from pathlib import Path
            def main(args):
                base = Path('base.yml')
                base.write_text(base.read_text().replace('warning', 'error'))
                print('{"status": "passed", "violations": []}')
                return 0
        """,
        },
    )

    result = evaluate(
        EvaluationOptions(
            config=tmp_path / "smelt.yml",
            baseline=tmp_path / "baseline",
            candidate=Path(__file__).resolve().parents[2],
            reports=tmp_path / "reports",
            pytest_targets=("tests",),
        )
    )

    assert result["status"] == "error"
    assert result["policy_unchanged"] is False
    assert result["comparison"] is None
    assert result["pytest"] == {"executed": False}
    assert set(result["config_inputs"]) == {
        (tmp_path / "base.yml").resolve().as_posix(),
        (tmp_path / "smelt.yml").resolve().as_posix(),
    }
