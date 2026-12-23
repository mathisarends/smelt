from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from smelt.diagnostics.debt import Debt
from smelt.diagnostics.groups import collapse_indirect, group_findings
from smelt.diagnostics.render.machine import render_json
from smelt.diagnostics.render.text import render_concise, render_text
from smelt.diagnostics.violation import ImportLink, Severity, Violation
from smelt.engine.check import CheckOptions
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

SHARED_WAIT = """import subprocess
def run_import():
    return subprocess.run(['python'], check=False)
def test_first():
    run_import()
def test_second():
    run_import()
"""


def _grouped(violations: Sequence[Violation]) -> list[dict[str, Any]]:
    return [group.to_json() for group in group_findings(violations)]


@pytest.mark.parametrize("renderer", [render_concise, render_text])
def test_shared_helper_has_one_repair_and_preserves_each_finding(
    tmp_path: Path, renderer: object
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_imports.py": SHARED_WAIT,
        },
    )
    report = check(tmp_path, CheckOptions(select=("tests/unbounded-wait",))).report
    document = json.loads(render_json(report))
    [group] = document["groups"]
    assert len(document["violations"]) == group["count"] == 2
    assert group["kind"] == "shared_helper"
    assert group["location"] == {
        "path": "tests/test_imports.py",
        "line": 3,
        "column": 12,
    }
    assert group["helper"] == {"name": "run_import", "definition_line": 2}
    assert [test["call_line"] for test in group["affected_tests"]] == [5, 7]
    assert sorted(group["violations"]) == sorted(
        finding.finding_id for finding in report.violations
    )
    assert _grouped(list(reversed(report.violations))) == document["groups"]
    text = (
        render_concise(report)
        if renderer is render_concise
        else render_text(report, lambda _path, _line: "")
    )
    assert text.count("Bound this operation") == 1
    assert "test_first" in text
    assert "test_second" in text
    assert report.summary_json()["warnings"] == 2


def test_shared_polling_helper_has_one_repair(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\n"
                "rules: {tests/unbounded-wait: {polling_loops: true}}\n"
            ),
            "app/__init__.py": "",
            "tests/test_jobs.py": (
                "import asyncio\n"
                "async def until_done(job):\n"
                "    while not job.done:\n"
                "        await asyncio.sleep(0)\n"
                "async def test_first(job):\n"
                "    await until_done(job)\n"
                "async def test_second(job):\n"
                "    await until_done(job)\n"
            ),
        },
    )
    report = check(tmp_path, CheckOptions(select=("tests/unbounded-wait",))).report
    document = json.loads(render_json(report))

    [group] = document["groups"]
    assert (group["kind"], group["count"]) == ("shared_helper", 2)
    assert group["location"] == {
        "path": "tests/test_jobs.py",
        "line": 3,
        "column": 5,
    }
    assert _grouped(report.violations) == document["groups"]


def test_shared_helper_groups_separate_operations_and_respect_suppression(
    tmp_path: Path,
) -> None:
    source = SHARED_WAIT.replace(
        "return subprocess.run(['python'], check=False)",
        "subprocess.run(['python'], check=False); subprocess.run(['other'], check=False)",
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_imports.py": source,
        },
    )
    report = check(tmp_path, CheckOptions(select=("tests/unbounded-wait",))).report
    groups = _grouped(report.violations)
    assert len(groups) == 2
    assert groups[0]["location"]["column"] != groups[1]["location"]["column"]
    assert render_concise(report).count("Bound this operation") == 2
    write_project(
        tmp_path,
        {
            "tests/test_imports.py": SHARED_WAIT.replace(
                "check=False)",
                "check=False)  # smelt: ignore[tests/unbounded-wait] -- parent enforces a deadline",
            )
        },
    )
    suppressed = check(tmp_path, CheckOptions(select=("tests/unbounded-wait",))).report
    assert suppressed.suppressed == 2
    assert _grouped(suppressed.violations) == []


def test_grouping_never_reintroduces_a_hidden_hint_or_filtered_finding(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_imports.py": SHARED_WAIT,
        },
    )
    report = check(tmp_path, CheckOptions(select=("tests/unbounded-wait",))).report
    first, second = report.violations
    report = replace(
        report,
        violations=(
            first,
            replace(second, severity=Severity.HINT),
        ),
    )
    assert _grouped(report.violations) == []
    assert "test_second" not in render_concise(report)
    report = replace(report, violations=(first,))
    assert _grouped(report.violations) == []


def test_group_metadata_preserves_existing_finding_and_debt_identities(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_imports.py": SHARED_WAIT,
        },
    )
    current = check(
        tmp_path, CheckOptions(select=("tests/unbounded-wait",))
    ).report.violations
    previous = []
    for finding in current:
        expected = dict(finding.expected or {})
        expected.pop("operation_location")
        expected["helper"] = {
            key: value
            for key, value in expected["helper"].items()
            if key not in {"definition_line", "call_lines"}
        }
        previous.append(replace(finding, expected=expected))
    assert [finding.finding_id for finding in previous] == [
        finding.finding_id for finding in current
    ]
    assert (
        Debt.from_violations(
            previous, lambda _finding: "subprocess.run(['python'], check=False)"
        ).entries
        == Debt.from_violations(
            current, lambda _finding: "subprocess.run(['python'], check=False)"
        ).entries
    )


def _import(
    path: str,
    edge: str,
    chain: tuple[ImportLink, ...] = (),
    code: str = "architecture/forbidden-layer-dependency",
) -> Violation:
    return Violation(
        code=code,
        rule="architecture/forbidden-layer-dependency",
        severity=Severity.ERROR,
        message=f"{edge} in {path}",
        path=path,
        line=1,
        source_module=path.removesuffix(".py").replace("/", "."),
        target_module="app.llm.providers.openai",
        import_chain=chain,
        edge=edge,
    )


def _through_facade(importer: str) -> tuple[ImportLink, ...]:
    return (
        ImportLink(importer, "app.llm", 1),
        ImportLink("app.llm", "app.llm.providers.openai", 3),
    )


class TestGroupFindings:
    def test_facade_groups_every_finding_it_relays(self) -> None:
        found = [
            _import(
                "app/chat/a.py",
                "chat.application -> infrastructure",
                _through_facade("app.chat.a"),
            ),
            _import(
                "app/chat/b.py",
                "chat.application -> infrastructure",
                _through_facade("app.chat.b"),
            ),
            _import(
                "app/user/c.py",
                "user.domain -> infrastructure",
                _through_facade("app.user.c"),
                code="architecture/cross-feature-import",
            ),
            _import("app/user/d.py", "user.domain -> infrastructure"),
        ]

        groups = _grouped(found)

        facade = next(g for g in groups if g["kind"] == "facade")
        assert facade == {
            "kind": "facade",
            "key": "app.llm",
            "count": 3,
            "rules": [
                "architecture/cross-feature-import",
                "architecture/forbidden-layer-dependency",
            ],
            "violations": [v.finding_id for v in found[:3]],
            "direct": 0,
            "transitive": 3,
            "edges": [
                "chat.application -> infrastructure",
                "user.domain -> infrastructure",
            ],
        }
        edges = {g["key"]: g for g in groups if g["kind"] == "edge"}
        assert (
            edges[
                "architecture/forbidden-layer-dependency chat.application -> infrastructure"
            ]["count"]
            == 2
        )
        mixed = edges.get(
            "architecture/forbidden-layer-dependency user.domain -> infrastructure"
        )
        assert mixed is None

    def test_edge_groups_count_direct_and_transitive(self) -> None:
        found = [
            _import("app/a.py", "a -> b"),
            _import("app/c.py", "a -> b", _through_facade("app.c")),
        ]

        [edge] = [g for g in _grouped(found) if g["kind"] == "edge"]

        assert (edge["direct"], edge["transitive"]) == (1, 1)

    def test_cause_joins_a_direct_import_and_the_findings_through_it(self) -> None:
        cause = _import("app/llm.py", "llm -> infrastructure")
        caused = [
            _import(
                f"app/chat/{name}.py",
                "chat -> infra",
                _through_facade(f"app.chat.{name}"),
            )
            for name in ("a", "b")
        ]
        other_rule = _import(
            "app/user/c.py",
            "user -> infra",
            _through_facade("app.user.c"),
            code="architecture/cross-feature-import",
        )

        groups = _grouped([*caused, cause, other_rule])

        assert [g for g in groups if g["kind"] == "cause"] == [
            {
                "kind": "cause",
                "key": "architecture/forbidden-layer-dependency app.llm -> app.llm.providers.openai",
                "count": 3,
                "rules": ["architecture/forbidden-layer-dependency"],
                "violations": [cause.finding_id, *(v.finding_id for v in caused)],
                "direct": 1,
                "transitive": 2,
                "cause": cause.finding_id,
            }
        ]

    def test_the_first_direct_import_on_the_chain_is_the_cause(self) -> None:
        indirect = _import(
            "app/chat/a.py", "chat -> infra", _through_facade("app.chat.a")
        )
        far = _import("app/llm.py", "llm -> infra")
        near = replace(_import("app/chat/a.py", "chat -> llm"), target_module="app.llm")

        causes = [g for g in _grouped([indirect, far, near]) if g["kind"] == "cause"]

        assert [g["cause"] for g in causes] == [near.finding_id]

    def test_a_chain_without_a_reported_direct_import_stays_listed(self) -> None:
        indirect = _import(
            "app/chat/a.py", "chat -> infra", _through_facade("app.chat.a")
        )
        other_rule = replace(
            _import("app/llm.py", "llm -> infra"),
            code="architecture/cross-feature-import",
        )

        listed, caused = collapse_indirect([indirect, other_rule], verbose=False)

        assert (listed, caused) == ([other_rule, indirect], {})

    def test_verbose_lists_every_caused_finding(self) -> None:
        indirect = _import(
            "app/chat/a.py", "chat -> infra", _through_facade("app.chat.a")
        )
        cause = _import("app/llm.py", "llm -> infra")

        assert collapse_indirect([indirect, cause], verbose=False) == (
            [cause],
            {cause.finding_id: 1},
        )
        assert collapse_indirect([indirect, cause], verbose=True) == (
            [cause, indirect],
            {},
        )

    def test_cycle_keeps_its_witness_path(self) -> None:
        chain = (
            ImportLink("app.features.x", "app.platform.auth", 6),
            ImportLink("app.platform.auth.guard", "app.features.y", 8),
        )
        cycle = Violation(
            code="architecture/import-cycle",
            rule="architecture/import-cycle",
            severity=Severity.ERROR,
            message="import cycle",
            path="app/features/x.py",
            import_chain=chain,
            expected={"cycle": ["features", "platform"], "type_checking_only": True},
            edge="features -> platform -> features",
        )

        [group] = _grouped([cycle])

        assert group["kind"] == "cycle"
        assert group["witness"] == [link.to_json() for link in chain]
        assert group["type_checking_only"] is True

    def test_test_moves_group_by_directories(self) -> None:
        def move(name: str) -> Violation:
            return Violation(
                code="tests/misplaced-test",
                rule="tests/misplaced-test",
                severity=Severity.ERROR,
                message=f"{name} belongs in tests/auth/infrastructure/",
                path=f"tests/auth/{name}",
                expected={"path": f"tests/auth/infrastructure/{name}"},
            )

        [group] = _grouped([move("test_a.py"), move("test_b.py")])

        assert group["key"] == "tests/auth/ -> tests/auth/infrastructure/"
        assert group["count"] == 2

    def test_order_is_deterministic(self) -> None:
        found = [_import(f"app/m{n}.py", f"e{n % 2} -> x") for n in range(4)]

        keys = [(g["kind"], g["key"]) for g in _grouped(found)]
        reversed_keys = [(g["kind"], g["key"]) for g in _grouped(list(reversed(found)))]

        assert (
            keys
            == reversed_keys
            == [
                ("edge", "architecture/forbidden-layer-dependency e0 -> x"),
                ("edge", "architecture/forbidden-layer-dependency e1 -> x"),
            ]
        )
