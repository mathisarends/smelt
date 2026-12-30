import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from smelt.config import SmeltConfig
from smelt.config.schema import SCHEMA_ID
from smelt.config.strict_yaml import load_yaml
from smelt.diagnostics.violation import DOCS_BASE_URL
from smelt.docs import (
    DOCS_DIR,
    INTEGRATIONS_DIR,
    SCHEMA_FILE,
    check_generated_files,
    write_generated_files,
)
from smelt.engine.rules.selection import rule_meta
from smelt.rules.registry import build_rule_set

ROOT = Path(__file__).resolve().parent.parent


def _inventory(root: Path, directory: str, pattern: str) -> set[str]:
    return {
        path.relative_to(root).as_posix()
        for path in (root / directory).rglob(pattern)
        if path.is_file()
    }


class TestReleaseMetadata:
    def test_python_native_and_lockfile_versions_agree(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        cargo = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
        versions = [
            project["project"]["version"],
            cargo["package"]["version"],
        ]
        for filename in ("uv.lock", "Cargo.lock"):
            lock = tomllib.loads((ROOT / filename).read_text(encoding="utf-8"))
            [package] = [p for p in lock["package"] if p["name"] == "smelt-cli"]
            versions.append(package["version"])

        assert len(set(versions)) == 1, f"Release versions differ: {versions}"

    def test_current_release_has_dated_notes_and_upgrade_entry_points(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        version = project["project"]["version"]
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

        assert re.search(
            rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}$",
            changelog,
            re.MULTILINE,
        )
        assert (
            f"[Unreleased]: https://github.com/mathisarends/smelt/compare/v{version}...HEAD"
            in changelog
        )
        assert (
            f"[{version}]: https://github.com/mathisarends/smelt/compare/" in changelog
        )
        assert (ROOT / "docs/upgrading.md").is_file()
        assert "docs/upgrading.md" in (ROOT / "README.md").read_text(encoding="utf-8")
        integrations = (ROOT / "docs/integrations.md").read_text(encoding="utf-8")
        assert set(re.findall(r"smelt-cli==([\d.]+)", integrations)) == {version}
        assert set(re.findall(r"rev: v([\d.]+)", integrations)) == {version}

    def test_package_readme_links_to_the_release(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ]
        readme = (ROOT / project["readme"]).read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^()\s]+)\)", readme)
        release = f"https://github.com/mathisarends/smelt/blob/v{project['version']}"

        assert any(link.startswith(f"{release}/docs/upgrading.md#") for link in links)
        assert f"{release}/CHANGELOG.md" in links
        assert all(link.startswith(("https://", "#")) for link in links)


class TestGeneratedFiles:
    def test_committed_files_are_current(self) -> None:
        stale = check_generated_files(ROOT)

        assert stale == [], "run `uv run python scripts/generate.py`"

    def test_writing_twice_changes_nothing(self, tmp_path: Path) -> None:
        write_generated_files(tmp_path)

        assert write_generated_files(tmp_path) == []

    def test_drift_check_detects_edits_missing_and_extra_files_without_writing(
        self, tmp_path: Path
    ) -> None:
        write_generated_files(tmp_path)
        assert check_generated_files(tmp_path) == []
        edited = tmp_path / "docs/rules/README.md"
        edited.write_text("incorrect rule advice", encoding="utf-8")
        manifest = tmp_path / "smelt/packs/dishka.json"
        manifest.write_text("{}", encoding="utf-8")
        missing = tmp_path / "docs/rules/architecture/forbidden-layer-dependency.md"
        missing.unlink()
        extra = tmp_path / "docs/rules/evaluation.json"
        extra.write_text("{}", encoding="utf-8")
        retired = tmp_path / "docs/rules/SMT000.md"
        retired.write_text("retired rule", encoding="utf-8")

        assert check_generated_files(tmp_path) == sorted(
            path.relative_to(tmp_path).as_posix()
            for path in (edited, missing, extra, retired, manifest)
        )
        assert edited.read_text(encoding="utf-8") == "incorrect rule advice"
        assert manifest.read_text(encoding="utf-8") == "{}"
        assert not missing.exists()
        assert extra.exists()
        assert retired.exists()

        write_generated_files(tmp_path)
        assert check_generated_files(tmp_path) == []
        assert not extra.exists()
        assert not retired.exists()

    def test_generator_cli_checks_without_writing_and_can_repair_drift(
        self, tmp_path: Path
    ) -> None:
        script = tmp_path / "scripts/generate.py"
        script.parent.mkdir()
        shutil.copyfile(ROOT / "scripts/generate.py", script)
        write_generated_files(tmp_path)
        command = [sys.executable, str(script)]
        clean = subprocess.run(
            [*command, "--check"], capture_output=True, check=False, timeout=30
        )
        assert clean.returncode == 0
        page = tmp_path / "docs/rules/architecture/forbidden-layer-dependency.md"
        original = page.read_bytes()
        page.write_text("stale advice", encoding="utf-8")

        drift = subprocess.run(
            [*command, "--check"], capture_output=True, check=False, timeout=30
        )
        assert drift.returncode == 1
        assert b"docs/rules/architecture/forbidden-layer-dependency.md" in drift.stdout
        assert page.read_text(encoding="utf-8") == "stale advice"

        subprocess.run(command, capture_output=True, check=True, timeout=30)
        assert page.read_bytes() == original
        assert check_generated_files(tmp_path) == []

    def test_no_leftover_pages(self, tmp_path: Path) -> None:
        write_generated_files(tmp_path)

        assert _inventory(ROOT, DOCS_DIR, "*.md") == _inventory(
            tmp_path, DOCS_DIR, "*.md"
        )


class TestSchema:
    def test_id_matches_the_published_path(self) -> None:
        schema = json.loads((ROOT / SCHEMA_FILE).read_text(encoding="utf-8"))

        assert schema["$id"] == SCHEMA_ID
        assert SCHEMA_ID.endswith(f"/{SCHEMA_FILE}")
        assert schema["title"] == "smelt.yml"

    def test_third_party_maps_layers_and_modules_to_library_lists(self) -> None:
        schema = json.loads((ROOT / SCHEMA_FILE).read_text(encoding="utf-8"))

        definitions = schema["$defs"]
        policy = definitions["ArchitectureConfig"]["properties"]["third_party"]
        library = definitions["Libraries"]

        assert policy["anyOf"][0]["additionalProperties"] == {
            "$ref": "#/$defs/Libraries"
        }
        assert {option.get("const", option["type"]) for option in library["anyOf"]} == {
            "any",
            "array",
        }


class TestRulePages:
    def test_inline_rule_examples_load_with_the_current_config(self) -> None:
        rules = build_rule_set().rules
        names = {rule.name for rule in rules}
        examples: set[str] = set()
        for rule in rules:
            doc = rule.explain()
            for text in (doc.rationale, doc.good, doc.fix):
                examples.update(re.findall(r"\brules: +\{[^{}\n]+\}", text))

        assert examples
        for example in sorted(examples):
            source = f"version: 5\nproject: {{root_packages: [app]}}\n{example}\n"
            config = SmeltConfig.model_validate(load_yaml(source))
            assert config.rules.keys() <= names, example

    def test_every_docs_url_points_at_a_page_with_repair_advice(self) -> None:
        rules = build_rule_set().rules
        assert rules
        for rule in rules:
            url = rule_meta(rule).docs_url
            assert url == f"{DOCS_BASE_URL}/{rule.code}.md"
            page = ROOT / DOCS_DIR / f"{rule.code}.md"
            assert rule.explain().fix in page.read_text(encoding="utf-8")

    def test_page_carries_the_how_to_fix_section(self) -> None:
        page = (ROOT / DOCS_DIR / "tests/misplaced-test.md").read_text(encoding="utf-8")

        assert "## How to fix\n\nMove or rename the file" in page
        assert page.startswith("# tests/misplaced-test\n")

    def test_indexes_separate_core_rules_from_integrations(self) -> None:
        index = (ROOT / DOCS_DIR / "README.md").read_text(encoding="utf-8")

        rules = build_rule_set().rules
        assert rules
        for rule in rules:
            if rule.integration is None:
                assert f"| [{rule.code}]({rule.code}.md) |" in index
                continue
            assert rule.code not in index
            folder = ROOT / INTEGRATIONS_DIR / str(rule.integration)
            overview = (folder / "README.md").read_text(encoding="utf-8")
            filename = rule.code.split("/", 1)[1] + ".md"
            assert f"| [{rule.code}]({filename}) |" in overview
            assert rule.explain().rationale in (folder / filename).read_text(
                encoding="utf-8"
            )
            legacy = ROOT / DOCS_DIR / f"{rule.code}.md"
            assert (
                f"../../integrations/{rule.integration!s}/{filename}"
                in legacy.read_text(encoding="utf-8")
            )
