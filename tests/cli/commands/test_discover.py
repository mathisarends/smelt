from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest

from smelt.engine import check
from tests.cli.conftest import imported_modules, run_cli
from tests.helpers import FIXTURES, write_project

GATEWAY = FIXTURES / "gateway"
NATIVE = Path(sysconfig.get_path("scripts")) / (
    "smelt.exe" if os.name == "nt" else "smelt"
)


class TestContext:
    def test_test_support_shows_only_applicable_conventions(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": """\
                    version: 4
                    project: {root_packages: [app], test_roots: [tests]}
                    style: {docstrings: interfaces, comments: forbid}
                    rules:
                      meta/missing-tool-suppression-reason: error
                      api/prefer-facade-import: warning
                      tests/private-access: error
                      layout/definition-order: error
                    """,
                "app/__init__.py": "",
                "tests/lifecycles.py": "# Wake the waiter.\n",
            },
        )
        monkeypatch.chdir(tmp_path)
        paths = ("tests/lifecycles.py", "tests/planned.py")
        expected = {
            "layout/forbidden-comment",
            "layout/forbidden-docstring",
            "meta/missing-tool-suppression-reason",
            "api/prefer-facade-import",
        }

        code, out, err = run_cli(capsys, "context", paths[0])
        assert (code, err) == (0, "")
        assert "Write no comments" in out
        assert "Write docstrings only on Protocols" in out
        assert "Give every noqa" in out

        code, out, err = run_cli(
            capsys, "context", *paths, "--guide", "--format", "json"
        )
        assert (code, err) == (0, "")
        for guide in json.loads(out):
            assert {entry["rule"] for entry in guide["rules"]} == expected
            assert all(entry["applies_to"] == "tests" for entry in guide["rules"])

        code, out, err = run_cli(capsys, "context", paths[0], "--format", "json")
        assert (code, err) == (0, "")
        brief = json.loads(out)
        assert set(brief["rules"]) == expected
        assert brief["violations"]["rules"] == ["layout/forbidden-comment"]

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

        monkeypatch.setattr(check, "run_check", unexpected_check)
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

        monkeypatch.setattr(check, "run_check", unexpected_check)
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


def test_markdown_context_shares_check_limits_and_handles_planned_targets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 4
project: {root_packages: [app], exclude: {vendor/**: External}}
docs:
  budgets:
    "docs/**/*.md": 10
    "docs/page.md": 4
rules:
  docs/missing-document-budget: warning
  docs/excess-paragraph-words: {max: 3}
  docs/excess-instruction-words: {max: 5}
  layout/definition-order: error
""",
            "app/__init__.py": "",
            "docs/page.md": "one two three",
            "vendor/page.md": "ignored",
        },
    )
    monkeypatch.chdir(tmp_path)
    code, out, err = run_cli(capsys, "context", "docs/page.md")
    assert (code, err) == (0, "")
    assert "Budget 4 words (docs/page.md)" in out
    assert "3 used" in out
    assert "1 left" in out
    assert "docs/excess-paragraph-words" in out
    assert "docs/excess-instruction-words" not in out
    code, out, err = run_cli(
        capsys,
        "context",
        "docs/page.md",
        "docs/new.md",
        "app/__init__.py",
        "--format",
        "json",
    )
    assert (code, err) == (0, "")
    page, planned, module = json.loads(out)
    assert page["scope"] == "document"
    assert page["document"]["remaining"] == 1
    assert page["document"]["paragraph_limit"] == 3
    assert set(page["rules"]) == {
        "docs/excess-document-words",
        "docs/missing-document-budget",
        "docs/excess-paragraph-words",
    }
    assert planned["planned"]
    assert planned["document"]["remaining"] == 10
    assert planned["document"]["words"] is None
    assert module["scope"] == "module"
    code, out, err = run_cli(capsys, "context", "notes.md", "--guide")
    assert (code, err) == (0, "")
    assert "No matching budget" in out
    assert "docs/missing-document-budget" in out
    assert "within 3 words" in out
    assert "layout/definition-order" not in out
    code, out, err = run_cli(
        capsys, "context", "vendor/page.md", "--guide", "--format", "json"
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["rules"] == []


def test_markdown_context_resolves_relative_paths_and_exceptions(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 4
project: {root_packages: [app]}
docs:
  markdown: ["docs/*.md"]
  budgets: {docs/start.md: 2}
rules:
  docs/missing-document-budget: warning
  docs/excess-paragraph-words: {max: 5}
ignore:
  - rule: docs/missing-document-budget
    paths: [docs/changes.md]
    reason: Release history grows with every version.
""",
            "app/__init__.py": "",
            "docs/start.md": "one two three",
        },
    )
    monkeypatch.chdir(tmp_path / "docs")
    code, out, err = run_cli(capsys, "context", "start.md", "--verbose")
    assert (code, err) == (0, "")
    assert "docs/start.md" in out
    assert "3 used" in out
    assert "1 over" in out
    code, out, err = run_cli(
        capsys, "context", "changes.md", "../README.md", "--guide", "--format", "json"
    )
    assert (code, err) == (0, "")
    changes, outside = json.loads(out)
    assert [rule["rule"] for rule in changes["rules"]] == [
        "docs/excess-paragraph-words"
    ]
    assert outside["rules"] == []


class TestStartup:
    @pytest.fixture
    def project(self, tmp_path: Path) -> Path:
        return write_project(
            tmp_path / "project",
            {
                "smelt.yml": """\
                    version: 4
                    project: {root_packages: [app]}
                    rules:
                      complexity/excess-positional-parameters: {severity: warning, max: 3}
                      modeling/anonymous-tuple-record: warning
                    """,
                "app/__init__.py": "",
            },
        )

    def test_the_guide_loads_only_rules_that_compute_their_instruction(
        self, project: Path
    ) -> None:
        modules = imported_modules(project, "context", "app/planned.py")

        assert "smelt.rules.structure.parameters" in modules
        assert "smelt.rules.structure.tuples" not in modules
        assert modules.isdisjoint(
            {
                "packaging",
                "smelt.diagnostics.debt",
                "smelt.diagnostics.render.machine",
                "smelt.engine.check",
            }
        )

    def test_context_loads_no_pydantic_plugins_of_the_environment(
        self, project: Path, tmp_path: Path
    ) -> None:
        installed = write_project(
            tmp_path / "installed",
            {
                "noisy_plugin.py": "print('plugin loaded')\nplugin = None\n",
                "noisy-1.0.dist-info/METADATA": "Name: noisy\nVersion: 1.0\n",
                "noisy-1.0.dist-info/entry_points.txt": (
                    "[pydantic]\nnoisy = noisy_plugin:plugin\n"
                ),
            },
        )

        completed = subprocess.run(  # noqa: S603 -- The installed launcher under test.
            [str(NATIVE), "context", "app/planned.py"],
            cwd=project,
            env={**os.environ, "PYTHONPATH": str(installed)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )

        assert (completed.returncode, completed.stderr) == (0, "")
        assert completed.stdout.startswith("app/planned.py [planned]")
