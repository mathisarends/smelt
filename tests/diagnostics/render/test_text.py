from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from smelt.diagnostics.render.text import render_concise, render_text
from smelt.diagnostics.report import ConfigurationDiagnostic
from smelt.diagnostics.violation import ImportLink, Severity, Violation
from tests.diagnostics.render.conftest import read_line

if TYPE_CHECKING:
    from smelt.diagnostics.report import Report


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
