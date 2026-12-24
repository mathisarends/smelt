import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from .installs import git, install, isolated_env
from .latency import (
    CONTEXT,
    PARAMETER_GROUPS,
    publish,
    revisions,
    sample_order,
    summarize,
)

_CHECK_EXIT_CODES = (0, 1)
_LAYERS = ("config", "model", "analysis", "rules", "engine", "cli")
_WARM_UPS = 1
_CONFIG = """\
version: {version}

project:
  root_packages: [corpus]
  source_roots: ["."]
  test_roots: [tests]

architecture:
  layers:
{layers}
  import_graph:
    transitive: true
  packages:
    layer-facades:
      match: corpus.*
      min_imports_to_bundle: 8
      test_access: mirrored

style:
  forbidden_names: [utils, helpers]
  private_modules: forbid
  dataclass_options: [slots]
  file_naming: {{yaml_extension: yml}}

tests:
  layout: mirror

rules:
  architecture/forbidden-layer-dependency: error
  architecture/import-cycle: error
  architecture/uncovered-source: error
  api/prefer-facade-import: warning
  layout/definition-order: error
  layout/file-name-convention: warning
  layout/module-name-convention: error
  layout/callee-before-caller: warning
  modeling/missing-dataclass-option: warning
  modeling/str-enum-value-convention: warning
  modeling/duplicate-class-name: warning
  complexity/excess-positional-parameters: {{severity: warning, max: 3}}
  complexity/excess-attribute-depth: warning
  complexity/duplicate-function: warning
  visibility/prefer-private-symbol: warning
  visibility/foreign-private-access: warning
  idioms/redundant-name-alias: warning
  typing/duplicate-literal-type: hint
  tests/misplaced-test: error
  tests/private-access: warning
  tests/vacuous-assertion: warning
  tests/missing-outcome-check: warning
"""
_MODULE = '''\
"""Module {index} of the {layer} layer."""

from dataclasses import dataclass
from enum import StrEnum
{imports}


class Kind{index}(StrEnum):
    FIRST = "first"
    SECOND = "second"


@dataclass(frozen=True, slots=True)
class Record{index}:
    name: str
    size: int
    kind: Kind{index} = Kind{index}.FIRST

    def doubled(self) -> int:
        return self.size * 2


def build_{index}(name: str, size: int) -> Record{index}:
    total = size
{calls}
    return Record{index}(name, total)
'''
_TEST = """\
from corpus.{layer}.module_{index} import Kind{index}, build_{index}


def test_build_{index}_keeps_the_name() -> None:
    record = build_{index}("name", 1)

    assert record.name == "name"
    assert record.kind is Kind{index}.FIRST
"""


def _policy(smelt: Path) -> tuple[int, str]:
    output = subprocess.check_output([str(smelt), "config", "schema"])
    schema = json.loads(output)
    if reference := schema["properties"]["version"].get("$ref"):
        readable_versions = schema["$defs"][reference.rsplit("/", 1)[-1]]["enum"]
        version = min(readable_versions)
    else:
        version = schema["properties"]["version"]["const"]
    rules = schema["$defs"]["RuleSettings"]["properties"]
    policy = _CONFIG
    if "layout/module-name-convention" not in rules:
        policy = (
            policy.replace(
                "architecture/forbidden-layer-dependency", "architecture/layer-boundary"
            )
            .replace("api/prefer-facade-import", "imports/prefer-package-import")
            .replace(
                "  layout/module-name-convention: error",
                "  layout/forbidden-module-name: error\n  layout/forbidden-private-module: error",
            )
            .replace(
                "  visibility/prefer-private-symbol: warning",
                "  visibility/internal-public-member: warning\n"
                "  visibility/internal-public-module-symbol: warning\n"
                "  visibility/internal-public-attribute: warning\n"
                "  visibility/test-only-public-function: warning\n"
                "  visibility/test-only-public-attribute: warning",
            )
        )
    return version, policy


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Time Smelt end to end on the repository and on synthetic projects."
    )
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument(
        "--release", help="also compare against this published revision"
    )
    parser.add_argument(
        "--smelt",
        action="append",
        default=[],
        metavar="NAME=PATH",
        help="time this installed smelt executable instead of building revisions",
    )
    parser.add_argument(
        "--installations",
        type=Path,
        help="keep the built revisions here, and reuse the ones already present",
    )
    parser.add_argument(
        "--wheels",
        type=Path,
        help="keep one built wheel per commit here, and reuse the ones already present",
    )
    parser.add_argument("--modules", type=int, default=1000)
    parser.add_argument(
        "--enforce",
        action="store_true",
        help="apply the CI regression checks to existing --smelt installations too",
    )
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.smelt and args.release is not None:
        parser.error("--release needs revision installs, omit --smelt")
    if args.repeats < 1 or args.modules < len(_LAYERS):
        parser.error("repeats must be positive and modules at least one per layer")
    repo = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="smelt-check-latency-") as temporary:
        parent = Path(temporary)
        if args.smelt:
            smelts = {
                name: Path(path).resolve()
                for name, path in (entry.split("=", 1) for entry in args.smelt)
            }
            self_roots = dict.fromkeys(smelts, repo)
        else:
            self_roots = install(
                repo,
                revisions(args.base, args.candidate, release=args.release),
                parent=args.installations or parent,
                env=isolated_env(repo),
                wheels=args.wheels,
            )
            smelts = {name: executable(root) for name, root in self_roots.items()}
        corpora = {}
        parameter_groups = {}
        project_by_policy: dict[tuple[int, str], Path] = {}
        for name, smelt in smelts.items():
            version, policy = _policy(smelt)
            project = project_by_policy.setdefault(
                (version, policy), parent / f"project-{len(project_by_policy)}"
            )
            corpus = project / "corpus"
            groups = project / "parameter-groups"
            if not project.exists():
                corpus.mkdir(parents=True)
                write_corpus(corpus, args.modules, version=version, policy=policy)
                write_parameter_groups(groups, version=version)
            corpora[name] = corpus
            parameter_groups[name] = groups
        times, profiles = benchmark(
            smelts,
            self_roots,
            corpora,
            parameter_groups=parameter_groups,
            repeats=args.repeats,
        )
    args.output.write_text(
        json.dumps({"times": times, "profiles": profiles}, indent=2) + "\n",
        encoding="utf-8",
    )
    table, failures = summarize(
        times,
        list(smelts),
        hooks=False,
        compare_release=args.release is not None,
    )
    publish(table, failures, enforce=not args.smelt or args.enforce)


def write_corpus(root: Path, modules: int, *, version: int, policy: str) -> None:
    chooser = random.Random(modules)  # noqa: S311 -- A reproducible layout, not a secret.
    layers = "\n".join(
        f"    {layer}:\n      path: {layer}\n      may_depend_on: [{', '.join(_LAYERS[:i])}]"
        for i, layer in enumerate(_LAYERS)
    )
    (root / "smelt.yml").write_text(
        policy.format(layers=layers, version=version), encoding="utf-8"
    )
    (root / "pyproject.toml").write_text(
        '[project]\nname = "corpus"\nversion = "0"\nrequires-python = ">=3.12"\n',
        encoding="utf-8",
    )
    placed: list[tuple[int, str]] = []
    for package in ("corpus", "tests"):
        (root / package).mkdir()
        (root / package / "__init__.py").write_text("", encoding="utf-8")
        for layer in _LAYERS:
            (root / package / layer).mkdir()
            (root / package / layer / "__init__.py").write_text("", encoding="utf-8")
    for layer in _LAYERS:
        manifests = root / "deploy" / layer
        manifests.mkdir(parents=True)
        (manifests / "settings.yml").write_text("enabled: true\n", encoding="utf-8")
    for number in range(modules):
        index = f"{number:05d}"
        layer_index = number * len(_LAYERS) // modules
        layer = _LAYERS[layer_index]
        lower = [entry for entry in placed if _LAYERS.index(entry[1]) < layer_index]
        dependencies = sorted(chooser.sample(lower, min(3, len(lower))))
        imports = "".join(
            f"\nfrom corpus.{dep_layer}.module_{dep:05d} import build_{dep:05d}"
            for dep, dep_layer in dependencies
        )
        calls = "\n".join(
            f'    total += build_{dep:05d}("{index}", 1).size'
            for dep, _ in dependencies
        )
        (root / "corpus" / layer / f"module_{index}.py").write_text(
            _MODULE.format(
                index=index,
                layer=layer,
                imports=imports,
                calls=calls or "    total += 0",
            ),
            encoding="utf-8",
        )
        (root / "tests" / layer / f"test_module_{index}.py").write_text(
            _TEST.format(index=index, layer=layer), encoding="utf-8"
        )
        placed.append((number, layer))
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "-m", "corpus")


def executable(root: Path) -> Path:
    scripts = "Scripts" if os.name == "nt" else "bin"
    suffix = ".exe" if os.name == "nt" else ""
    return root / ".venv" / scripts / f"smelt{suffix}"


def write_parameter_groups(root: Path, *, version: int) -> None:
    package = root / "handlers"
    package.mkdir(parents=True)
    (root / "smelt.yml").write_text(
        f"version: {version}\n"
        "project: {root_packages: [handlers]}\n"
        "rules: {complexity/duplicate-parameter-group: hint}\n",
        encoding="utf-8",
    )
    (package / "__init__.py").touch()
    for module in range(30):
        functions = [
            f"def handle_{group}(event, queue, timeout, retries, priority, option_{group}): ..."
            for group in range(8)
        ]
        (package / f"module_{module}.py").write_text(
            "\n".join(functions) + "\n", encoding="utf-8"
        )


def benchmark(
    smelts: dict[str, Path],
    self_roots: dict[str, Path],
    corpora: dict[str, Path],
    *,
    parameter_groups: dict[str, Path],
    repeats: int,
) -> tuple[dict[str, dict[str, list[float]]], dict[str, dict[str, str]]]:
    env = {**os.environ}
    env.pop("SMELT_PROFILE", None)
    profiled = {**env, "SMELT_PROFILE": "1"}
    times: dict[str, dict[str, list[float]]] = {}
    profiles: dict[str, dict[str, str]] = {}
    for name, smelt in smelts.items():
        verify_parameter_groups(smelt, parameter_groups[name])
    for workload, (roots, args, edits) in workloads(
        self_roots, corpora, parameter_groups
    ).items():
        samples: dict[str, list[float]] = {name: [] for name in smelts}
        times[workload] = samples
        for i in range(_WARM_UPS + repeats):
            if edits:
                _edit_corpora(corpora, i, staged="--staged" in args)
            for name in sample_order(list(smelts), i):
                elapsed, _ = run_command(smelts[name], roots[name], args, env=env)
                if i >= _WARM_UPS:
                    samples[name].append(elapsed)
                sys.stdout.write(f"{workload}, {name}, sample {i}: {elapsed:.3f}s\n")
                sys.stdout.flush()
        profiles[workload] = {
            name: run_command(smelts[name], roots[name], args, env=profiled)[1]
            for name in smelts
        }
        if edits:
            for corpus in dict.fromkeys(corpora.values()):
                git(corpus, "reset", "--quiet", "--hard", "HEAD")
                git(corpus, "clean", "--quiet", "--force")
    return times, profiles


def verify_parameter_groups(smelt: Path, root: Path) -> None:
    output = subprocess.check_output(
        [
            str(smelt),
            "check",
            "--select",
            "complexity/duplicate-parameter-group",
            "--show-hints",
            "--format",
            "json",
        ],
        cwd=root,
    )
    groups = sorted(
        item["expected"]["functions"]
        for item in json.loads(output)["violations"]
        if item["rule"] == "complexity/duplicate-parameter-group"
    )
    if groups != [30] * 8 + [240]:
        raise RuntimeError(
            f"{smelt} reported unexpected parameter group sizes: {groups}"
        )


def run_command(
    smelt: Path, cwd: Path, args: list[str], *, env: dict[str, str]
) -> tuple[float, str]:
    start = time.perf_counter()
    completed = subprocess.run(
        [str(smelt), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        check=False,
    )
    elapsed = time.perf_counter() - start
    if completed.returncode not in _CHECK_EXIT_CODES:
        output = (completed.stdout + completed.stderr).decode(errors="replace")
        raise RuntimeError(f"{smelt} {args} failed in {cwd}:\n{output}")
    return elapsed, completed.stderr.decode(errors="replace")


def _edit_corpora(corpora: dict[str, Path], sample: int, *, staged: bool) -> None:
    for corpus in dict.fromkeys(corpora.values()):
        edited = _edit(corpus, sample)
        if staged:
            git(corpus, "add", "--", str(edited.relative_to(corpus)))


def _edit(corpus: Path, sample: int) -> Path:
    path = corpus / "corpus" / "engine" / "module_edit.py"
    path.write_text(
        f'"""An edited module."""\n\n\ndef edited() -> int:\n    return {sample}\n',
        encoding="utf-8",
    )
    return path


class _Workload(NamedTuple):
    roots: dict[str, Path]
    args: list[str]
    edits: bool = False


def workloads(
    self_roots: dict[str, Path],
    corpora: dict[str, Path],
    parameter_groups: dict[str, Path],
) -> dict[str, _Workload]:
    return {
        "self: strict full check": _Workload(
            self_roots,
            ["check", "--strict-coverage", "--fail-on", "warning"],
        ),
        "synthetic: full check": _Workload(corpora, ["check"]),
        CONTEXT: _Workload(corpora, ["context", "corpus/engine/module_planned.py"]),
        PARAMETER_GROUPS: _Workload(
            parameter_groups,
            [
                "check",
                "--select",
                "complexity/duplicate-parameter-group",
                "--show-hints",
                "--format",
                "concise",
            ],
        ),
        "synthetic: staged edit": _Workload(corpora, ["check", "--staged"], edits=True),
        "synthetic: changed edit": _Workload(
            corpora, ["check", "--changed", "--base", "HEAD"], edits=True
        ),
    }


if __name__ == "__main__":
    main()
