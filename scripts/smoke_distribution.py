import json
import os
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

_COMMAND_TIMEOUT_SECONDS = 240
_NATIVE_BUILD_TIMEOUT_SECONDS = 900


def smoke(directory: Path) -> None:
    distributions = [*directory.glob("*.whl"), *directory.glob("*.tar.gz")]
    if not distributions:
        raise ValueError("no distributions to smoke-test")
    for distribution in distributions:
        with tempfile.TemporaryDirectory(prefix="smelt-wheel-") as temporary:
            temporary_root = Path(temporary)
            root = temporary_root.resolve()
            environment = root / "environment"
            run(["uv", "venv", "--python", sys.executable, str(environment)], root)
            scripts = environment / ("Scripts" if os.name == "nt" else "bin")
            python = scripts / ("python.exe" if os.name == "nt" else "python")
            binary = scripts / ("smelt.exe" if os.name == "nt" else "smelt")
            run(
                ["uv", "pip", "install", "--python", str(python), str(distribution)],
                root,
                timeout_seconds=_NATIVE_BUILD_TIMEOUT_SECONDS,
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
            check_version(binary, python, root, package=package.parent)
            stubs = ("style.pyi", "architecture.pyi", "rules/__init__.pyi")
            if not (package.parent / "py.typed").is_file() or not all(
                "RulePack" in (package.parent / name).read_text(encoding="utf-8")
                for name in stubs
            ):
                raise AssertionError("missing installed rule declarations")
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
            check_policy(binary, root)
            check_extensions(binary, root)
            check_caller(binary, distribution, root)
            sys.stdout.write(f"Installed and checked {distribution.name}\n")


def check_caller(binary: Path, distribution: Path, root: Path) -> None:
    project = root / "project"
    package = project / "app/domain"
    package.mkdir(parents=True)
    (project / "app/__init__.py").write_text("")
    (package / "__init__.py").write_text("")
    (package / "browser.py").write_text("class Browser:\n    def emit(self): pass\n")
    caller = package / "caller.py"
    caller.write_text("from .browser import Browser\nBrowser().emit()\n")
    (project / "smelt.yml").write_text(
        "version: 5\nproject: {root_packages: [app]}\n"
        "architecture:\n  layers: {domain: []}\n  root_paths: {domain: domain}\n"
        "  import_graph: {transitive: true}\n"
        "overrides:\n"
        "    api:\n"
        "      match: app\n"
        "      rules:\n"
        "        visibility/prefer-private-symbol: on\n"
        "        complexity/unused-definition: on\n"
    )
    command = [str(binary), "check", "--format", "json"]
    if json.loads(run(command, project))["violations"]:
        raise AssertionError("installed checker reported the valid caller")
    caller.write_text("")
    edited = json.loads(run(command, project, expected_exit=1))
    if [finding["rule"] for finding in edited["violations"]] != [
        "complexity/unused-definition"
    ]:
        raise AssertionError("installed checker lost the removed caller")
    if distribution.suffix == ".whl":
        with zipfile.ZipFile(distribution) as wheel:
            [entry] = [
                name
                for name in wheel.namelist()
                if name.endswith(f".data/scripts/{binary.name}")
            ]
            if binary.read_bytes() != wheel.read(entry):
                raise AssertionError("installed executable differs from the wheel")
        overlay = [
            "uv",
            "run",
            "--no-project",
            "--isolated",
            "--python",
            sys.executable,
            "--with",
            str(distribution),
            "python",
            "-m",
            "smelt",
            "check",
            "--format",
            "json",
        ]
        module = json.loads(run(overlay, project, expected_exit=1))
        if module["violations"] != edited["violations"]:
            raise AssertionError("uv overlay and installed checker disagree")


def check_policy(binary: Path, root: Path) -> None:
    project = root / "policy-project"
    (project / "app").mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "app"\n', encoding="utf-8"
    )
    check_policy_upgrade(binary, project)
    base = project / ".smelt/base.yml"
    previous = base.read_bytes()
    if not previous.startswith(b"# Project settings preserved from Smelt Policy "):
        raise AssertionError("the migrated base must belong to the project")
    cli = str(binary)
    run([cli, "style", "sync"], project)
    if base.read_bytes() != previous:
        raise AssertionError("style sync replaced a migrated base")
    config = project / "smelt.yml"
    config.write_text(
        "version: 6\nextends: [.smelt/style.yml]\nproject: {root_packages: [app]}\n"
        "architecture: {shared: [app]}\n",
        encoding="utf-8",
    )
    run([cli, "architecture", "init"], project)
    architecture = project / ".smelt/architecture.yml"
    before = architecture.read_bytes(), config.read_bytes()
    run([cli, "style", "sync"], project)
    run([cli, "style", "sync", "--check", "--active"], project)
    if before != (architecture.read_bytes(), config.read_bytes()):
        raise AssertionError("style sync changed project settings")
    for domain in ("style", "architecture"):
        run([cli, domain, "show"], project)
        run([cli, domain, "check"], project)
    run([cli, "check"], project)
    if (project / ".smelt/ruff.toml").exists():
        raise AssertionError("style sync wrote a Ruff configuration")


def check_policy_upgrade(binary: Path, project: Path) -> None:
    config = project / "smelt.yml"
    base = project / ".smelt/base.yml"
    source = project / "app/__init__.py"
    rule = "complexity/excess-boolean-terms"
    config.write_text(
        "version: 5\nextends: [.smelt/base.yml]\nproject: {root_packages: [app]}\n"
        "architecture: {shared: [app]}\n",
        encoding="utf-8",
    )
    base.parent.mkdir()
    base.write_text(
        "# Smelt Policy 0.35.0. `smelt policy sync` writes this file.\n"
        "rules:\n  frameworks/prefer-pydantic-model: off\n"
        f"  {rule}: {{state: on, max: 3}}\n",
        encoding="utf-8",
    )
    source.write_text(
        "def ready(task):\n"
        "    if task.due and task.active and task.assigned and task.open:\n"
        "        return True\n    return False\n",
        encoding="utf-8",
    )
    before = config.read_bytes(), base.read_bytes()
    migrate = [str(binary), "config", "migrate"]
    preview = run(migrate, project)
    if "pydantic/prefer-model" not in preview:
        raise AssertionError("the preview missed the renamed rule")
    if (config.read_bytes(), base.read_bytes()) != before:
        raise AssertionError("the preview wrote the project or its base")
    run([*migrate, "--write"], project)
    check = [str(binary), "check", "--format", "json"]
    report = json.loads(run(check, project, expected_exit=1))
    if report["summary"]["findings"] != 1 or report["violations"][0]["rule"] != rule:
        raise AssertionError("the migrated rule must fail the check")
    source.write_text(
        "def ready(task):\n"
        "    if not task.due:\n"
        "        return False\n"
        "    return task.active and task.assigned and task.open\n",
        encoding="utf-8",
    )
    run(check, project)


def check_extensions(binary: Path, root: Path) -> None:
    project = root / "extension-project"
    (project / "app").mkdir(parents=True)
    (project / "app/__init__.py").write_text(
        "from sample import Runner\njob_runner = Runner()\n", encoding="utf-8"
    )
    (project / "smelt.yml").write_text(
        "version: 6\nproject: {root_packages: [app]}\n"
        "extensions: [.smelt/sample.json]\nrules: {sample/runner-name: on}\n",
        encoding="utf-8",
    )
    source = project / ".smelt/pack.py"
    source.parent.mkdir()
    source.write_text(
        "from smelt.style import RulePack, instances\n"
        'sdk = RulePack("sample")\n'
        "sdk.require(\n"
        '    "runner-name",\n'
        '    instances.of("sample.Runner").when_unique().named("runner"),\n'
        '    hint="Use runner.",\n'
        ")\n",
        encoding="utf-8",
    )
    build = [str(binary), "extensions", "build", "--output", ".smelt/sample.json"]
    run(build, project)
    run([*build, "--check"], project)
    run([str(binary), "explain", "sample"], project)
    report = json.loads(
        run([str(binary), "check", "--format", "json"], project, expected_exit=1)
    )
    if [item["rule"] for item in report["violations"]] != ["sample/runner-name"]:
        raise AssertionError("the installed client must run the local pack")


def check_version(binary: Path, python: Path, root: Path, *, package: Path) -> None:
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
    for path in ("policy/style.yml", "config/rule_options.json", "rules/catalog.json"):
        expected = (manifest.parent / "smelt" / path).read_text(encoding="utf-8")
        if (package / path).read_text(encoding="utf-8") != expected:
            raise AssertionError(f"installed {path} differs from the build source")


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


def run(
    command: list[str],
    root: Path,
    *,
    timeout_seconds: int = _COMMAND_TIMEOUT_SECONDS,
    expected_exit: int = 0,
) -> str:
    completed = subprocess.run(
        command,
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=timeout_seconds,
    )
    if completed.returncode != expected_exit:
        raise RuntimeError(
            f"{command[0]} exited with {completed.returncode}:\n{completed.stderr}\n{completed.stdout}"
        )
    return completed.stdout


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve())
