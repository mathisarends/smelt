"""Install native distributions in clean environments outside the checkout."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

# Installing the source distribution compiles the native core in release mode.
BUILD_TIMEOUT = 900


def run(command: list[str], root: Path, *, timeout: int = 240) -> str:
    completed = subprocess.run(
        command,
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=timeout,
    )
    if completed.returncode:
        raise RuntimeError(f"{command[0]} failed:\n{completed.stderr}")
    return completed.stdout


def check_version(binary: Path, python: Path, root: Path) -> None:
    manifest = Path(__file__).resolve().parent.parent / "pyproject.toml"
    expected_version = tomllib.loads(manifest.read_text(encoding="utf-8"))["project"][
        "version"
    ]
    version = run([str(binary), "--version"], root).strip()
    metadata_version = run(
        [
            str(python),
            "-c",
            "from importlib.metadata import version; print(version('smelt-cli'))",
        ],
        root,
    ).strip()
    if version != f"smelt {expected_version}" or metadata_version != expected_version:
        raise AssertionError("distribution version differs from release manifest")


def check_skill(binary: Path, root: Path) -> None:
    run([str(binary), "skill", "install"], root)
    skill = root / ".agents/skills/smelt"
    if {path.name for path in skill.iterdir()} != {"SKILL.md", "VERSION"}:
        raise AssertionError("expected only the skill and its version")
    installed_version = (skill / "VERSION").read_text(encoding="utf-8").strip()
    if run([str(binary), "--version"], root).strip() != f"smelt {installed_version}":
        raise AssertionError("skill version differs from installed CLI")
    stale = skill / "obsolete.md"
    stale.write_text("old skill content", encoding="utf-8")
    run([str(binary), "skill", "install", "--force"], root)
    if stale.exists() or not (skill / "SKILL.md").is_file():
        raise AssertionError("skill replacement retained stale files")


def check_policy(binary: Path, python: Path, distribution: Path, root: Path) -> None:
    project = root / "policy-project"
    (project / "app").mkdir(parents=True)
    (project / "app/__init__.py").write_bytes(b"")
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = "ruff.base.toml"\n', encoding="utf-8"
    )
    (project / "smelt.yml").write_text(
        "version: 4\nextends: [smelt.base.yml]\nproject: {root_packages: [app]}\n",
        encoding="utf-8",
    )
    for action in ("sync", "check", "show"):
        run([str(binary), "policy", action], project)
    if distribution.suffix == ".whl":
        run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                f"smelt-cli[policy] @ {distribution.as_uri()}",
            ],
            root,
        )
        if not (binary.parent / ("ruff.exe" if os.name == "nt" else "ruff")).is_file():
            raise AssertionError("the policy extra did not install Ruff")
        if "All checks passed." not in run([str(binary), "verify"], project):
            raise AssertionError("installed verify did not run all checks")


def smoke(directory: Path) -> None:
    distributions = [*directory.glob("*.whl"), *directory.glob("*.tar.gz")]
    if not distributions:
        raise ValueError("no distributions to smoke-test")
    for distribution in distributions:
        with tempfile.TemporaryDirectory(prefix="smelt-wheel-") as temporary:
            root = Path(temporary).resolve()
            environment = root / "environment"
            run(["uv", "venv", "--python", sys.executable, str(environment)], root)
            scripts = environment / ("Scripts" if os.name == "nt" else "bin")
            python = scripts / ("python.exe" if os.name == "nt" else "python")
            binary = scripts / ("smelt.exe" if os.name == "nt" else "smelt")
            run(
                ["uv", "pip", "install", "--python", str(python), str(distribution)],
                root,
                timeout=BUILD_TIMEOUT,
            )
            package = Path(
                run(
                    [str(python), "-c", "import smelt; print(smelt.__file__)"], root
                ).strip()
            )
            if not package.resolve().is_relative_to(environment.resolve()):
                raise AssertionError(
                    f"smoke test imported outside its wheel: {package}"
                )
            check_version(binary, python, root)
            bundled = package.parent / "skills/smelt"
            if {path.name for path in bundled.iterdir()} != {"SKILL.md"}:
                raise AssertionError("expected only SKILL.md in the bundled skill")
            catalog = package.parent / "rules/catalog.json"
            if not json.loads(catalog.read_text(encoding="utf-8")):
                raise AssertionError("missing packaged rule catalog")
            for arguments in (
                ["--version"],
                ["rules"],
                ["explain", "architecture/forbidden-layer-dependency"],
                ["explain", "layout/redundant-module-name", "--format", "json"],
                ["explain", "visibility", "--format", "json"],
                ["config", "schema"],
            ):
                run([str(binary), *arguments], root)
            check_skill(binary, root)
            check_policy(binary, python, distribution, root)
            project = root / "project"
            package = project / "app/domain"
            package.mkdir(parents=True)
            (project / "app/__init__.py").write_text("")
            (package / "__init__.py").write_text("")
            (package / "browser.py").write_text(
                "class Browser:\n    def emit(self): pass\n"
            )
            caller = package / "caller.py"
            caller.write_text("from .browser import Browser\nBrowser().emit()\n")
            (project / "smelt.yml").write_text(
                "version: 3\nproject: {root_packages: [app]}\n"
                "architecture:\n  layers:\n    domain: {path: domain}\n"
                "  import_graph: {transitive: true}\n"
                "overrides:\n"
                "    api:\n"
                "      match: app\n"
                "      rules:\n"
                "        visibility/prefer-private-symbol: warning\n"
                "        complexity/unused-definition: warning\n"
            )
            command = [str(binary), "check", "--format", "json"]
            if json.loads(run(command, project))["violations"]:
                raise AssertionError("installed checker reported the valid caller")
            caller.write_text("")
            edited = json.loads(run(command, project))
            if [finding["rule"] for finding in edited["violations"]] != [
                "complexity/unused-definition"
            ]:
                raise AssertionError("installed checker lost the removed caller")
            print(f"Installed and checked {distribution.name}")  # noqa: T201


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve())
