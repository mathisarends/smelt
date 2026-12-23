from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from itertools import chain
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

from smelt.config import ConfigError, load_config

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.config.documents import JsonObject

TEST_QUALITY_CODES = (
    "tests/private-access",
    "tests/forbidden-mock",
    "tests/string-patch-target",
    "tests/excess-patches",
    "tests/missing-outcome-check",
    "tests/vacuous-assertion",
    "tests/unbounded-wait",
    "tests/independent-case-loop",
    "tests/missing-await-assertion",
)

_LAUNCHER = """import sys
from pathlib import Path
root = Path(sys.argv.pop(1)).resolve()
expected = root / 'smelt' / '__init__.py'
if not expected.is_file():
    raise SystemExit(f'missing Smelt package: {expected}')
sys.path.insert(0, str(root))
import smelt
if Path(smelt.__file__).resolve() != expected.resolve():
    raise SystemExit('unexpected Smelt import origin')
from smelt.cli import main
raise SystemExit(main(sys.argv[1:]))
"""


@dataclass(frozen=True, slots=True)
class EvaluationOptions:
    config: Path
    baseline: Path
    candidate: Path
    reports: Path
    python: Path = field(default_factory=lambda: Path(sys.executable))
    select: tuple[str, ...] = TEST_QUALITY_CODES
    timeout_seconds: float = 60
    pytest_targets: tuple[str, ...] = ()
    test_python: Path | None = None
    pytest_args: tuple[str, ...] = ()
    python_paths: tuple[Path, ...] = ()
    source_revision: str | None = None


class EvaluationStatus(StrEnum):
    COMPLETE = "complete"
    TESTS_FAILED = "tests-failed"
    ERROR = "error"


_EXIT_CODES = {
    EvaluationStatus.COMPLETE: 0,
    EvaluationStatus.TESTS_FAILED: 1,
    EvaluationStatus.ERROR: 2,
}


@dataclass(frozen=True, slots=True)
class ProcessRun:
    args: tuple[str, ...]
    cwd: Path
    timeout_seconds: float
    exit: int | None
    stdout: str
    stderr: str
    error: str | None
    duration_seconds: float

    def failed(self, error: str) -> ProcessRun:
        return replace(self, error=self.error or error)

    def write(self, output: Path, label: str) -> None:
        (output / f"{label}.stdout.txt").write_text(self.stdout, encoding="utf-8")
        (output / f"{label}.stderr.txt").write_text(self.stderr, encoding="utf-8")

    def to_json(self) -> dict[str, Any]:
        return asdict(self) | {"cwd": str(self.cwd)}


@dataclass(frozen=True, slots=True)
class UpdatedFinding:
    before: JsonObject
    after: JsonObject


@dataclass(frozen=True, slots=True)
class ReportComparison:
    before: Mapping[str, int]
    after: Mapping[str, int]
    added: tuple[JsonObject, ...]
    removed: tuple[JsonObject, ...]
    updated: tuple[UpdatedFinding, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "interpretation": "Recognition changes under the same input; counts are not confirmed defects or test-effectiveness scores.",
        }


@dataclass(frozen=True, slots=True)
class Evaluation:
    config: Path
    config_sha256: str
    config_inputs: Mapping[str, str]
    policy_unchanged: bool
    source_revision: str | None
    analysis: Mapping[str, ProcessRun]
    comparison: ReportComparison | None
    pytest: ProcessRun | None

    @property
    def status(self) -> EvaluationStatus:
        if self.comparison is None:
            return EvaluationStatus.ERROR
        if self.pytest is None:
            return EvaluationStatus.COMPLETE
        if self.pytest.error:
            return EvaluationStatus.ERROR
        return (
            EvaluationStatus.TESTS_FAILED
            if self.pytest.exit != 0
            else EvaluationStatus.COMPLETE
        )

    @property
    def exit_code(self) -> int:
        return _EXIT_CODES[self.status]

    def to_json(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "status": self.status,
            "exit_code": self.exit_code,
            "config": str(self.config),
            "config_sha256": self.config_sha256,
            "config_inputs": dict(self.config_inputs),
            "policy_unchanged": self.policy_unchanged,
            "source_revision": self.source_revision,
            "analysis": {label: run.to_json() for label, run in self.analysis.items()},
            "comparison": self.comparison.to_json() if self.comparison else None,
            "pytest": (
                {"executed": True, **self.pytest.to_json()}
                if self.pytest
                else {"executed": False}
            ),
            "limits": [
                "Static findings require semantic review.",
                "Only explicitly requested pytest targets execute; no mutation testing is implied.",
                "Use a fixed snapshot/revision for source stability; config bytes are checked for concurrent changes.",
            ],
        }


@dataclass(frozen=True, slots=True)
class _PackageCheck:
    run: ProcessRun
    report: JsonObject | None = None

    def write(self, output: Path, label: str) -> None:
        self.run.write(output, label)
        payload = self.report or {
            "schema_version": 1,
            "status": "error",
            "error": {"kind": self.run.error, "exit": self.run.exit},
        }
        _write_json(output / f"{label}.json", payload)


def evaluate(
    options: EvaluationOptions,
) -> Evaluation:  # smelt: ignore[visibility/prefer-private-symbol] -- Public evaluation entry point called by excluded scripts/evaluate.py.
    if not math.isfinite(options.timeout_seconds) or options.timeout_seconds <= 0:
        raise ValueError("timeout must be finite and positive")
    config = options.config.resolve()
    policy_hash = hashlib.sha256(config.read_bytes()).hexdigest()
    policy_inputs = _policy_inputs(config)
    output = options.reports.resolve()
    output.mkdir(parents=True, exist_ok=True)
    baseline = _check_package(options, options.baseline, config)
    baseline.write(output, "baseline")
    candidate = _check_package(options, options.candidate, config)
    candidate.write(output, "candidate")
    try:
        policy_unchanged = _policy_inputs(config) == policy_inputs
    except OSError:
        policy_unchanged = False
    comparison = (
        _compare_reports(baseline.report, candidate.report)
        if policy_unchanged and baseline.report and candidate.report
        else None
    )
    tests = (
        _run_tests(options, config.parent, output)
        if comparison and options.pytest_targets
        else None
    )
    evaluation = Evaluation(
        config=config,
        config_sha256=policy_hash,
        config_inputs=policy_inputs,
        policy_unchanged=policy_unchanged,
        source_revision=options.source_revision,
        analysis={"baseline": baseline.run, "candidate": candidate.run},
        comparison=comparison,
        pytest=tests,
    )
    if tests is not None:
        tests.write(output, "pytest")
    else:
        for name in ("pytest.stdout.txt", "pytest.stderr.txt"):
            (output / name).write_text("", encoding="utf-8")
    _write_json(output / "evaluation.json", evaluation.to_json())
    return evaluation


def _write_json(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _check_package(
    options: EvaluationOptions, package: Path, config: Path
) -> _PackageCheck:
    command = [
        str(options.python),
        "-c",
        _LAUNCHER,
        str(package.resolve()),
        "check",
        "--config",
        str(config),
        "--format",
        "json",
    ]
    if options.select:
        command.extend(["--select", ",".join(options.select)])
    run = _run_process(command, config.parent, options.timeout_seconds)
    try:
        report = json.loads(run.stdout)
    except ValueError:
        return _PackageCheck(run.failed("invalid-json"))
    if (
        run.exit not in (0, 1)
        or not isinstance(report, dict)
        or report.get("status") not in ("passed", "failed")
        or not isinstance(report.get("violations"), list)
    ):
        return _PackageCheck(run.failed("analysis-failed"))
    if not all(map(_is_finding, report["violations"])):
        return _PackageCheck(run.failed("invalid-report"))
    return _PackageCheck(run, report)


def _is_finding(finding: object) -> bool:
    return (
        isinstance(finding, dict)
        and isinstance(finding.get("rule"), str)
        and isinstance(finding.get("expected"), dict | None)
    )


def _run_tests(options: EvaluationOptions, cwd: Path, output: Path) -> ProcessRun:
    environment = dict(os.environ)
    if options.python_paths:
        environment["PYTHONPATH"] = os.pathsep.join(
            [
                *(str(path.resolve()) for path in options.python_paths),
                environment.get("PYTHONPATH", ""),
            ]
        )
    command = [
        str(options.test_python or options.python),
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        *options.pytest_args,
        *options.pytest_targets,
        "--basetemp",
        str(output / "pytest-temp"),
    ]
    run = _run_process(command, cwd, options.timeout_seconds, env=environment)
    return run if run.exit in (0, 1) else run.failed("pytest-incomplete")


def _policy_inputs(config: Path) -> dict[str, str]:
    try:
        files = load_config(config).inputs
    except ConfigError:
        files = (config,)
    return {
        path.as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in files
    }


def _compare_reports(before: dict[str, Any], after: dict[str, Any]) -> ReportComparison:
    remaining: dict[str, deque[JsonObject]] = defaultdict(deque)
    for finding in before["violations"]:
        remaining[_identity(finding)].append(finding)
    added: list[JsonObject] = []
    updated: list[UpdatedFinding] = []
    for finding in after["violations"]:
        previous = remaining[_identity(finding)]
        if not previous:
            added.append(finding)
            continue
        old = previous.popleft()
        if old != finding:
            updated.append(UpdatedFinding(before=old, after=finding))
    return ReportComparison(
        before=_rule_counts(before["violations"]),
        after=_rule_counts(after["violations"]),
        added=tuple(added),
        removed=tuple(chain.from_iterable(remaining[key] for key in sorted(remaining))),
        updated=tuple(updated),
    )


def _rule_counts(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(finding["rule"] for finding in findings)
    return dict(sorted(counts.items()))


def _identity(finding: dict[str, Any]) -> str:
    expected = finding.get("expected") or {}
    return json.dumps(
        [
            finding.get(key)
            for key in (
                "path",
                "line",
                "column",
                "source_module",
                "target_module",
            )
        ]
        + [expected.get("test"), expected.get("operation")],
        sort_keys=True,
    )


def _run_process(
    args: list[str],
    cwd: Path,
    timeout_seconds: float,
    *,
    env: dict[str, str] | None = None,
) -> ProcessRun:
    start = perf_counter()
    exit_code = None
    error = None
    try:
        process = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
        exit_code, stdout, stderr = process.returncode, process.stdout, process.stderr
    except subprocess.TimeoutExpired as exc:
        stdout, stderr = _decoded(exc.stdout), _decoded(exc.stderr)
        error = "process-timeout"
    except OSError as exc:
        stdout, stderr = "", str(exc)
        error = "process-start-failed"
    return ProcessRun(
        args=tuple(args),
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        exit=exit_code,
        stdout=stdout,
        stderr=stderr,
        error=error,
        duration_seconds=round(perf_counter() - start, 3),
    )


def _decoded(value: str | bytes | None) -> str:
    return (
        value.decode("utf-8", errors="replace")
        if isinstance(value, bytes)
        else value or ""
    )
