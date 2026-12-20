from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.cli.commands import discover
from tests.cli.conftest import run_cli
from tests.helpers import FIXTURES

if TYPE_CHECKING:
    from pathlib import Path

GATEWAY = FIXTURES / "gateway"


class TestContext:
    def test_verbose_test_path_shows_only_test_rules(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (tmp_path / "app").mkdir()
        (tmp_path / "app/__init__.py").write_text("")
        (tmp_path / "tests").mkdir()
        (tmp_path / "smelt.yml").write_text(
            "version: 4\nproject: {root_packages: [app], test_roots: [tests]}\n"
            "rules: {tests/private-access: warning, layout/definition-order: error}\n"
        )
        monkeypatch.chdir(tmp_path)
        code, out, err = run_cli(capsys, "context", "tests/test_store.py", "--verbose")
        assert (code, err) == (0, "")
        assert out.startswith("Test: tests/test_store.py [planned]")
        assert "tests/private-access" in out
        assert "layout/definition-order" not in out
        assert "Current violations:" in out

    def test_planned_paths_share_instructions_without_analysis(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def unexpected_check(*args: object, **kwargs: object) -> None:
            pytest.fail("the short context ran a check")

        monkeypatch.setattr(discover, "run_check", unexpected_check)
        monkeypatch.chdir(clean_project)
        paths = ("app/domain/a.py", "app/domain/b.py", "app/application/c.py")
        code, out, err = run_cli(capsys, "context", *paths)
        assert (code, err) == (0, "")
        assert out.count("From layer domain, import no other layer") == 1
        assert "From layer application, import only domain" in out
        assert out.count("[planned]") == 3
        assert "--guide" in out
        assert len(out.split()) < 130
        code, data, err = run_cli(
            capsys, "context", *paths, "--guide", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert [item["target"]["path"] for item in json.loads(data)] == list(paths)

    def test_invalid_second_path_returns_one_error_without_partial_output(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(clean_project)
        code, data, err = run_cli(
            capsys, "context", "app.domain", "unknown", "--format", "json"
        )
        assert (code, err) == (2, "")
        assert json.loads(data)["error"]["input"]["value"] == "unknown"

    def test_places_a_planned_file_and_dotted_module(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(clean_project)

        code, out, err = run_cli(
            capsys, "context", "app/domain/new_entity.py", "--format", "json"
        )

        data = json.loads(out)
        assert (code, err) == (0, "")
        assert (data["module"], data["layer"], data["planned"]) == (
            "app.domain.new_entity",
            "domain",
            True,
        )
        code, out, err = run_cli(
            capsys, "context", "app.application.service", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert json.loads(out)["module"] == "app.application.service"

    def test_a_guide_skips_analysis(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def unexpected_check(*args: object, **kwargs: object) -> None:
            pytest.fail("context --guide ran a check")

        monkeypatch.setattr(discover, "run_check", unexpected_check)
        monkeypatch.chdir(clean_project)

        code, out, err = run_cli(
            capsys, "context", "app/domain/new_entity.py", "--guide", "--format", "json"
        )

        data = json.loads(out)
        assert (code, err) == (0, "")
        assert (data["target"]["module"], data["layer"]) == (
            "app.domain.new_entity",
            "domain",
        )
        assert {
            "rule": "architecture/forbidden-layer-dependency",
            "family": "architecture",
            "severity": "error",
            "applies_to": "source",
            "instruction": "From layer domain, import no other layer",
        } in data["rules"]

    def test_reports_the_current_layer_violations(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = clean_project / "app/domain/order.py"
        module.write_text("from app.application import service\n", encoding="utf-8")
        monkeypatch.chdir(clean_project)
        code, report, err = run_cli(capsys, "check", "--format", "json")
        assert (code, err) == (1, "")
        assert "architecture/forbidden-layer-dependency" in {
            v["rule"] for v in json.loads(report)["violations"]
        }

        code, output, err = run_cli(
            capsys, "context", "app.domain.order", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert (
            "architecture/forbidden-layer-dependency"
            in json.loads(output)["violations"]["rules"]
        )

        module.write_text("", encoding="utf-8")
        code, output, err = run_cli(
            capsys, "context", "app.domain.order", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert (
            "architecture/forbidden-layer-dependency"
            not in json.loads(output)["violations"]["rules"]
        )

    def test_survives_unrelated_syntax_error(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (clean_project / "app/application/broken.py").write_text(
            "def broken(:\n", encoding="utf-8"
        )
        monkeypatch.chdir(clean_project)

        code, out, err = run_cli(capsys, "context", "app.domain", "--format", "json")

        data = json.loads(out)
        assert (code, err) == (0, "")
        assert data["layer"] == "domain"
        assert data["violations"] is None
        assert "broken.py" in data["analysis_error"]
        assert (
            "Current violations: unavailable"
            in run_cli(capsys, "context", "app.domain", "--verbose")[1]
        )

    def test_describes_a_feature(self, capsys: pytest.CaptureFixture[str]) -> None:
        code, out, _ = run_cli(
            capsys,
            "--config",
            str(GATEWAY / "smelt.yml"),
            "context",
            "voice",
            "--verbose",
        )

        assert code == 0
        assert out.startswith("Feature: voice   (gateway.features.voice)\n")

    def test_a_path_is_relative_to_cwd(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(GATEWAY / "src" / "gateway")

        code, out, _ = run_cli(capsys, "context", "shared", "--format", "json")

        assert code == 0
        assert json.loads(out)["module"] == "gateway.shared"

    def test_an_unknown_target_suggests_a_feature(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, _, err = run_cli(
            capsys, "--config", str(GATEWAY / "smelt.yml"), "context", "voic"
        )

        assert code == 2
        assert 'did you mean "voice"?' in err
