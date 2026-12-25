from __future__ import annotations

from dataclasses import replace

from smelt.diagnostics.render.finding import render_finding
from smelt.diagnostics.render.style import TextStyle
from tests.diagnostics.render.conftest import (
    LAYER_VIOLATION,
    ROLE_VIOLATION,
    read_line,
)

PLAIN = TextStyle(color=False)


class TestLocation:
    def test_header_names_location_and_rule(self) -> None:
        out = render_finding(ROLE_VIOLATION, read_line, PLAIN)

        assert out.splitlines()[0] == (
            "gw/features/voice/infra/sql.py:1:7  layout/role-file"
        )

    def test_project_findings_have_a_placeholder_location(self) -> None:
        finding = replace(ROLE_VIOLATION, path=None, line=None, column=None)

        out = render_finding(finding, read_line, PLAIN)

        assert out.startswith("<project>  layout/role-file")

    def test_concise_findings_take_one_line(self) -> None:
        out = render_finding(
            LAYER_VIOLATION, read_line, TextStyle(color=False, concise=True)
        )

        assert out == (
            "gw/features/voice/domain/calls.py:1:1 "
            "architecture/forbidden-layer-dependency "
            "domain must not import infrastructure -> Depend on a port instead."
        )

    def test_hint_can_be_left_to_a_shared_listing(self) -> None:
        out = render_finding(ROLE_VIOLATION, read_line, PLAIN, show_hint=False)

        assert "Hint:" not in out


class TestSnippet:
    def test_color_highlights_the_rule_and_carets(self) -> None:
        out = render_finding(LAYER_VIOLATION, read_line, TextStyle(color=True))

        assert "\x1b[1marchitecture/forbidden-layer-dependency\x1b[0m" in out
        assert "\x1b[31m^^^^" in out


class TestExpected:
    def test_empty_details_and_duplicate_fix_explanations_are_hidden(self) -> None:
        finding = replace(
            LAYER_VIOLATION,
            expected={
                "section": None,
                "internal_references": [],
                "fix_reason": "preserve imports",
                "fix_blocker": {"line": 1},
            },
            hint="Review ordering: preserve imports",
        )

        out = render_finding(finding, read_line, PLAIN)

        assert "None" not in out
        assert "(none)" not in out
        assert "fix blocker" not in out
        assert out.count("preserve imports") == 1

    def test_test_candidates_are_listed_and_machine_keys_hidden(self) -> None:
        candidate = {
            "module": "app.auth.application.bootstrap",
            "kind": "module",
            "source": "app/auth/application/bootstrap.py",
            "test_path": "tests/auth/application/test_bootstrap.py",
            "imports": ["AdminBootstrap"],
            "via": ["app.auth.application"],
        }
        finding = replace(
            ROLE_VIOLATION,
            expected={
                "source": "app/auth/bootstrap.py",
                "subject": "ambiguous",
                "candidates": [candidate],
            },
        )

        out = render_finding(finding, read_line, PLAIN)

        assert (
            "  Source: app/auth/bootstrap.py\n"
            "  Candidates:\n"
            "    app/auth/application/bootstrap.py (AdminBootstrap via "
            "app.auth.application) → tests/auth/application/test_bootstrap.py\n"
        ) in out
        assert "ambiguous" not in out

    def test_details_are_labelled_by_name_without_constant_flags(self) -> None:
        finding = replace(
            ROLE_VIOLATION,
            expected={
                "suggested_name": "_hits",
                "automatic_rename": False,
                "automatic_rewrite": False,
            },
        )

        out = render_finding(finding, read_line, PLAIN)

        assert "  Suggested name: _hits\n" in out
        assert "Automatic" not in out

    def test_boolean_details_read_as_yes_or_no(self) -> None:
        finding = replace(ROLE_VIOLATION, expected={"owner_known": True})

        out = render_finding(finding, read_line, PLAIN)

        assert "  Owner known: yes\n" in out
