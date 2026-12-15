from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.render.text import (
    render_concise,
    render_ignore_usage,
    render_text,
)
from smelt.diagnostics.report import ConfigurationDiagnostic
from smelt.diagnostics.violation import ImportLink, Severity, Violation
from smelt.engine.check import CheckOptions
from tests.diagnostics.render.conftest import read_line
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from smelt.diagnostics.report import Report

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
# A Python dictionary printed as it is, or a SHA-256 digest.
RAW_EVIDENCE = re.compile(r"\{'|\b[0-9a-f]{64}\b")


class TestIgnoredByPolicy:
    def test_summary_counts_findings_ignore_entries_hide(self, report: Report) -> None:
        report.ignored = 11

        out = render_text(report, read_line)

        assert out.endswith(
            "1 suppressed · 11 ignored by policy · 2 in debt · 4 modules\n"
        )

    def test_each_entry_is_listed_with_its_count_and_reason(self) -> None:
        coverage = {
            "ignores": [
                {
                    "key": "ignore[0]",
                    "source": "smelt.yml",
                    "rule": "complexity/excess-attribute-depth",
                    "modules": [],
                    "paths": ["app/bridge/**"],
                    "reason": "Bridge payloads mirror the API.",
                    "ignored": 11,
                },
                {
                    "key": "members.libs/core.ignore[0]",
                    "source": "libs/core/smelt.yml",
                    "rule": "architecture",
                    "modules": ["core.legacy.**"],
                    "paths": ["libs/core/scripts/*.py"],
                    "reason": "Scheduled for removal.",
                    "ignored": 0,
                },
            ]
        }

        assert render_ignore_usage(coverage) == (
            "Ignored by policy:\n"
            "  smelt.yml ignore[0]: 11 complexity/excess-attribute-depth in "
            "app/bridge/** — Bridge payloads mirror the API.\n"
            "  libs/core/smelt.yml members.libs/core.ignore[0]: 0 architecture in "
            "libs/core/scripts/*.py, core.legacy.** — Scheduled for removal.\n"
        )

    def test_a_configuration_without_entries_lists_nothing(self) -> None:
        assert render_ignore_usage({"ignores": []}) == ""
        assert render_ignore_usage(None) == ""


class TestViolations:
    def test_member_statistics_include_root_and_unattributed_hints(
        self, report: Report
    ) -> None:
        report.violations = [
            replace(report.violations[0], member="services/api"),
            replace(report.violations[1], member="."),
            report.violations[2],
        ]

        out = render_concise(report, statistics=True, by="member")

        assert "1  services/api" in out
        assert "1  ." in out
        assert "1  <project>" in out

    def test_concise_lists_findings_without_detail_blocks(self, report: Report) -> None:
        out = render_concise(report)

        assert (
            "gw/features/voice/domain/calls.py:1:1 architecture/forbidden-layer-dependency domain must not import infrastructure -> Depend on a port instead."
            in out
        )
        assert "Chain:" not in out
        assert "Expected" not in out
        assert "[error]" not in out

    def test_empty_details_and_duplicate_fix_explanations_are_hidden(
        self, report: Report
    ) -> None:
        report.violations = [
            replace(
                report.violations[0],
                expected={
                    "section": None,
                    "internal_references": [],
                    "fix_reason": "preserve imports",
                    "fix_blocker": {"line": 1},
                },
                hint="Review ordering: preserve imports",
            )
        ]
        out = render_text(report, read_line)

        assert "None" not in out
        assert "(none)" not in out
        assert "fix blocker" not in out
        assert out.count("preserve imports") == 1

    def test_related_import_ordering_findings_share_one_display(
        self, report: Report
    ) -> None:
        report.violations = [
            replace(
                report.violations[0],
                code="layout/definition-order",
                rule="layout/definition-order",
                path="app/__init__.py",
                edge=None,
                import_chain=(),
                message="imports appear after later definition groups",
                line=line,
                expected={"scope": "module"},
            )
            for line in (2, 3, 4)
        ]
        out = render_text(report, read_line)

        assert out.count("layout/definition-order") == 1
        assert "lines 2, 3, 4" in out
        assert len(report.violations) == 3

    def test_full_report(self, report: Report) -> None:
        assert render_text(report, read_line) == (
            "gw/features/voice/domain/calls.py:1:1  architecture/forbidden-layer-dependency  [error]\n"
            "  domain must not import infrastructure\n"
            "    from gw.features.voice.infra import sql\n"
            "    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n"
            "  Chain: gw.features.voice.domain.calls → gw.features.voice.infra.sql\n"
            "  Allowed: domain → (nothing)\n"
            "  Hint: Depend on a port instead.\n"
            "\n"
            "gw/features/voice/infra/sql.py:1:7  layout/role-file  [warning]\n"
            "  port Sessions must be defined in voice/application/ports.py\n"
            "    class SqlSessions:\n"
            "          ^^^^^^^^^^^\n"
            "  Expected: voice/application/ports.py\n"
            "  Hint: Move Sessions to voice/application/ports.py and update its imports.\n"
            "\n"
            "✗ 1 error · 1 warning · 1 hint (use --show-hints) · 1 suppressed · "
            "2 in debt · 4 modules\n"
        )

    def test_hints_are_shown_on_request(self, report: Report) -> None:
        out = render_text(report, read_line, show_hints=True)

        assert (
            "gw/features/voice/infra/  architecture/unclassified-module  [hint]" in out
        )
        assert out.endswith(
            "✗ 1 error · 1 warning · 1 hint · 1 suppressed · 2 in debt · 4 modules\n"
        )

    def test_color_wraps_severity_and_carets(self, report: Report) -> None:
        out = render_text(report, read_line, color=True)

        assert "\x1b[31m[error]\x1b[0m" in out
        assert "\x1b[31m^^^^" in out

    def test_test_candidates_are_listed_and_machine_keys_hidden(
        self, report: Report
    ) -> None:
        candidate = {
            "module": "app.auth.application.bootstrap",
            "kind": "module",
            "source": "app/auth/application/bootstrap.py",
            "test_path": "tests/auth/application/test_bootstrap.py",
            "imports": ["AdminBootstrap"],
            "via": ["app.auth.application"],
        }
        report.violations = [
            replace(
                report.violations[1],
                expected={
                    "source": "app/auth/bootstrap.py",
                    "subject": "ambiguous",
                    "candidates": [candidate],
                },
            )
        ]

        out = render_text(report, read_line)

        assert (
            "  Source: app/auth/bootstrap.py\n"
            "  Candidates:\n"
            "    app/auth/application/bootstrap.py (AdminBootstrap via "
            "app.auth.application) → tests/auth/application/test_bootstrap.py\n"
        ) in out
        assert "ambiguous" not in out

    def test_repair_shared_by_several_findings_is_listed_once(
        self, report: Report
    ) -> None:
        first = report.violations[1]
        report.violations = [first, replace(first, line=2), replace(first, line=3)]
        hint = "Move Sessions to voice/application/ports.py and update its imports."

        out = render_concise(report)

        assert out.count(hint) == 1
        assert (
            f"Repairs shared by several findings (shown once):\n  layout/role-file (3x): {hint}\n"
        ) in out
        assert f"{first.path}:2:7 {first.rule} {first.message}\n" in out

    def test_unique_repair_stays_with_its_finding(self, report: Report) -> None:
        out = render_text(report, read_line)

        assert "Repairs shared" not in out
        assert "  Hint: Depend on a port instead.\n" in out

    def test_details_are_labelled_by_name_without_constant_flags(
        self, report: Report
    ) -> None:
        report.violations = [
            replace(
                report.violations[1],
                expected={
                    "suggested_name": "_hits",
                    "automatic_rename": False,
                    "automatic_rewrite": False,
                },
            )
        ]

        out = render_text(report, read_line)

        assert "  Suggested name: _hits\n" in out
        assert "Automatic" not in out

    def test_boolean_details_read_as_yes_or_no(self, report: Report) -> None:
        report.violations = [
            replace(report.violations[1], expected={"owner_known": True})
        ]

        out = render_text(report, read_line)

        assert "  Owner known: yes\n" in out


class TestRepeatedEdges:
    def test_edges_behind_several_findings_are_counted(self, report: Report) -> None:
        first = report.violations[0]
        report.violations = [
            *(replace(first, path=f"gw/calls_{n}.py") for n in range(3)),
            replace(
                first,
                code="architecture/cross-feature-import",
                edge="voice.domain -> billing.domain",
            ),
            replace(
                first,
                code="architecture/cross-feature-import",
                edge="voice.domain -> billing.domain",
            ),
            replace(
                first,
                code="architecture/cross-feature-import",
                edge="voice.domain -> chat.domain",
            ),
        ]

        out = render_text(report, read_line)

        assert (
            'Repeated dependency edges (often one decision or fix each; JSON "edge"):\n'
            "  3x architecture/forbidden-layer-dependency voice.domain -> voice.infra\n"
            "  2x architecture/cross-feature-import voice.domain -> billing.domain\n"
            "\n"
        ) in out
        assert "chat.domain" not in out.split("Repeated")[1]

    def test_facades_relaying_indirect_findings_are_counted(
        self, report: Report
    ) -> None:
        first = report.violations[0]
        chain = (
            ImportLink("gw.chat.a", "gw.llm", 1),
            ImportLink("gw.llm", "gw.llm.providers", 2),
        )
        report.violations = [
            replace(first, path=f"gw/chat/{n}.py", import_chain=chain) for n in range(2)
        ]

        out = render_text(report, read_line)

        assert (
            'Indirect findings by the module relaying them (JSON "groups"):\n'
            "  2x gw.llm (voice.domain -> voice.infra)\n"
        ) in out

    def test_single_findings_have_no_edge_block(self, report: Report) -> None:
        assert "Repeated dependency edges" not in render_text(report, read_line)

    def test_more_than_five_edges_are_cut(self, report: Report) -> None:
        first = report.violations[0]
        report.violations = [
            replace(first, edge=f"a{n} -> b") for n in range(7) for _ in range(2)
        ]

        out = render_text(report, read_line)

        assert (
            "  2x architecture/forbidden-layer-dependency a4 -> b\n  … 2 more\n" in out
        )


class TestIndirectFindings:
    def test_indirect_findings_collapse_under_their_direct_cause(
        self, report: Report
    ) -> None:
        direct = report.violations[0]
        report.violations = [*(_through(direct, f"gw.m{n}") for n in range(3)), direct]

        out = render_text(report, read_line)

        assert "(indirectly)" not in out
        assert (
            "  Hint: Depend on a port instead.\n"
            "  +3 indirect findings through this import (--verbose lists them)\n"
        ) in out
        assert "✗ 4 errors (1 direct)" in out

    def test_concise_collapses_indirect_findings(self, report: Report) -> None:
        direct = report.violations[0]
        report.violations = [_through(direct, "gw.m"), direct]

        out = render_concise(report)

        assert (
            "-> Depend on a port instead.\n"
            "  +1 indirect finding through this import (--verbose lists them)\n"
        ) in out
        assert "(indirectly)" not in out

    def test_verbose_lists_indirect_findings_after_the_direct_ones(
        self, report: Report
    ) -> None:
        direct, role = report.violations[:2]
        report.violations = [_through(direct, "gw.m"), direct, role]

        out = render_text(report, read_line, verbose=True)

        assert "indirect finding through" not in out
        assert (
            out.index("must not import infrastructure\n")
            < out.index("port Sessions")
            < out.index("(indirectly)")
        )
        assert "✗ 2 errors (1 direct)" in out

    def test_an_indirect_finding_without_a_direct_cause_stays_listed(
        self, report: Report
    ) -> None:
        direct, role = report.violations[:2]
        allowed = replace(
            direct, import_chain=(), target_module="gw.features.voice.app"
        )
        report.violations = [_through(direct, "gw.m"), allowed, role]

        out = render_text(report, read_line)

        assert out.index("port Sessions") < out.index("(indirectly)")
        assert "indirect finding through" not in out
        assert "✗ 2 errors (1 direct) · 1 warning" in out


def _through(direct: Violation, module: str) -> Violation:
    """A finding in `module` that reaches the target through `direct`'s import."""
    link = direct.import_chain[0]
    return replace(
        direct,
        path=f"{module.replace('.', '/')}.py",
        message=f"{module} must not import infrastructure (indirectly)",
        source_module=module,
        import_chain=(ImportLink(module, link.importer, 3), link),
    )


class TestEvidence:
    def test_decisions_read_as_kind_and_line_without_hashes(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-constructor-decisions: error}\n",
                "app/__init__.py": "",
                "app/policy.py": """
                    class ReconnectPolicy:
                        def __init__(self, delays, limit):
                            for delay in delays:
                                if delay < 0:
                                    raise ValueError(delay)
                            self.limit = 3 if limit is None else limit
                    """,
            },
        )

        out = _text(root)

        assert "  Decisions: for (3), if (4), raise (5), ifexp (6)\n" in out
        assert "Decision edges" not in out

    def test_module_imports_list_each_module_once_by_package(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-module-imports: {severity: error, max: 1}}\n",
                "app/__init__.py": "",
                "app/pkg/__init__.py": "",
                "app/pkg/a.py": "",
                "app/pkg/b.py": "",
                "app/use.py": "import app.pkg.a\nimport app.pkg.b\n",
            },
        )

        out = _text(root)

        assert "  Imports by package: app.pkg: app.pkg.a, app.pkg.b\n" in out
        assert "  Modules:" not in out
        assert "Import edges" not in out

    def test_listed_objects_name_what_a_reader_acts_on(self, report: Report) -> None:
        report.violations = [
            replace(
                report.violations[0],
                expected={
                    "witness_edges": [{"importer": "a", "imported": "b", "line": 1}],
                    "test_references": [{"path": "tests/test_a.py", "line": 2}],
                    "annotations": [{"line": 9, "text": "AsyncIterator[int]"}],
                    "blocked_exports": [
                        {"definition": "a.b.C", "suggested_import": "from .b import C"}
                    ],
                    "other": [{"weight": 1}],
                },
            )
        ]

        out = render_text(report, read_line)

        assert "Witness edges" not in out
        assert "  Test references: tests/test_a.py:2\n" in out
        assert "  Annotations: AsyncIterator[int] (9)\n" in out
        assert "  Blocked exports: from .b import C\n" in out
        assert "  Other: weight: 1\n" in out

    @pytest.mark.parametrize(
        "project",
        sorted(
            path.name
            for path in FIXTURES.glob("rust_parity*")
            if (path / "smelt.yml").is_file()
            and path.name != "rust_parity_syntax_error"
        ),
    )
    def test_no_rule_prints_a_raw_dictionary_or_a_hash(self, project: str) -> None:
        out = _text(FIXTURES / project)

        assert RAW_EVIDENCE.search(out) is None


def _text(root: Path) -> str:
    """The text report of every rule on `root`, hints included, without source lines."""
    outcome = check(root, CheckOptions(select=("ALL",)))
    return render_text(outcome.report, lambda _path, _line: "", show_hints=True)


class TestStatistics:
    def test_statistics_replace_the_listing(self, report: Report) -> None:
        out = render_text(report, read_line, statistics=True, show_hints=True)

        assert out == (
            "1  architecture/forbidden-layer-dependency  [error]\n"
            "1  architecture/unclassified-module         [hint]\n"
            "1  layout/role-file                         [warning]\n"
            "\n"
            "✗ 1 error · 1 warning · 1 hint · 1 suppressed · 2 in debt · 4 modules\n"
        )

    def test_requested_statistics_count_hints_without_show_hints(
        self, report: Report
    ) -> None:
        out = render_text(report, read_line, statistics=True)

        assert "1  architecture/unclassified-module         [hint]\n" in out

    def test_long_listing_ends_with_statistics(self, report: Report) -> None:
        many = replace(report, violations=report.violations * 6)

        out = render_text(many, read_line)

        assert out.endswith(
            "6  architecture/forbidden-layer-dependency  [error]\n"
            "6  layout/role-file                         [warning]\n"
            "\n"
            "✗ 6 errors · 6 warnings · 6 hints (use --show-hints) · 1 suppressed · "
            "2 in debt · 4 modules\n"
        )

    def test_short_listing_has_no_statistics(self, report: Report) -> None:
        out = render_text(report, read_line)

        assert "\n1  architecture/forbidden-layer-dependency" not in out


class TestSummary:
    def test_no_architecture_has_no_incomplete_policy_banner(
        self, clean_report: Report
    ) -> None:
        clean_report.coverage = {
            "architecture_configured": False,
            "complete": False,
            "mode": "configured",
            "counts": {"uncovered": 12},
        }
        assert "Policy coverage" not in render_text(clean_report, read_line)
        clean_report.coverage = {**clean_report.coverage, "mode": "strict"}
        assert "Policy coverage: incomplete" in render_text(clean_report, read_line)

    def test_concise_reports_coverage_only_when_incomplete(
        self, clean_report: Report
    ) -> None:
        clean_report.coverage = {"complete": True, "mode": "strict", "counts": {}}
        assert "Policy coverage" not in render_concise(clean_report)
        assert "Policy coverage: complete" in render_text(clean_report, read_line)
        clean_report.coverage = {**clean_report.coverage, "complete": False}
        assert "Policy coverage: incomplete" in render_concise(clean_report)

    def test_concise_omits_usage_limits(self, report: Report) -> None:
        report.violations = [
            replace(report.violations[0], expected={"usage_scope": {"files": 1}})
        ]

        assert "Usage limits" not in render_concise(report)
        assert "Usage limits" in render_text(report, read_line)

    def test_clean_report_lists_the_categories(self, clean_report: Report) -> None:
        assert render_text(clean_report, read_line) == (
            "✓ architecture ✓ layout · 4 modules\n"
        )

    def test_clean_report_with_color(self, clean_report: Report) -> None:
        assert render_text(clean_report, read_line, color=True) == (
            "\x1b[32m✓ architecture\x1b[0m \x1b[32m✓ layout\x1b[0m · 4 modules\n"
        )


class TestConfigurationDiagnostics:
    def test_configuration_hints_are_listed_without_show_hints(
        self, clean_report: Report
    ) -> None:
        clean_report.configuration_diagnostics = [
            ConfigurationDiagnostic(
                "smelt.yml",
                "architecture.layers",
                "review configuration",
                Severity.HINT,
            )
        ]

        out = render_text(clean_report, read_line)

        assert "hint: smelt.yml: architecture.layers: review configuration\n" in out
        assert "--show-hints" not in out
