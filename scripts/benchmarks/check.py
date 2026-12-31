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
    DUPLICATE_FUNCTIONS,
    publish,
    revisions,
    sample_order,
    summarize,
)
from .sources import CHECK_EXIT_CODES, SELF_CHECK, executable, shared_sources

_LAYERS = ("config", "model", "analysis", "rules", "engine", "cli")
_WARM_UPS = 1
_NAMED_PLACEMENTS = 4
_LEGACY_STYLE = """\
style:
  forbidden_names: [utils, helpers]
  private_modules: forbid
  dataclass_options: [slots]
  file_naming: {{yaml_extension: yml}}

"""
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

{legacy_style}tests:
  layout: mirror

rules:
  architecture/forbidden-layer-dependency: on
  architecture/import-cycle: on
  architecture/uncovered-source: on
  api/prefer-facade-import: on
  layout/definition-order: on
  layout/file-name-convention: on
  layout/module-name-convention: on
  layout/callee-before-caller: on
  modeling/missing-dataclass-option: on
  modeling/str-enum-value-convention: on
  modeling/duplicate-class-name: on
  complexity/excess-positional-parameters: {{max: 3}}
  complexity/excess-attribute-depth: on
  complexity/duplicate-function: on
  visibility/prefer-private-symbol: on
  visibility/foreign-private-access: on
  idioms/redundant-name-alias: on
  typing/duplicate-literal-type: on
  tests/misplaced-test: on
  tests/private-access: on
  tests/vacuous-assertion: on
  tests/missing-outcome-check: on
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
    field = schema["properties"]["version"]
    if reference := field.get("$ref"):
        field = schema["$defs"][reference.rsplit("/", 1)[-1]]
    version = field["const"] if "const" in field else min(field["enum"])
    rules = schema["$defs"]["RuleSettings"]["properties"]
    split = "layer_modules" in schema["$defs"]["ArchitectureConfig"]["properties"]
    policy = _CONFIG.replace("{layers}", _layer_rows(version, split=split))
    if "style" in schema["properties"]:
        policy = policy.replace("{legacy_style}", _LEGACY_STYLE)
    else:
        policy = (
            policy.replace("{legacy_style}", "")
            .replace(
                "layout/file-name-convention: on",
                "layout/file-name-convention: {{yaml_extension: yml}}",
            )
            .replace(
                "layout/module-name-convention: on",
                "layout/module-name-convention: {{forbidden_names: [utils, helpers], private_modules: forbid}}",
            )
            .replace(
                "modeling/missing-dataclass-option: on",
                "modeling/missing-dataclass-option: {{required: [slots]}}",
            )
        )
    if "layout/module-name-convention" not in rules:
        policy = (
            policy.replace(
                "architecture/forbidden-layer-dependency", "architecture/layer-boundary"
            )
            .replace("api/prefer-facade-import", "imports/prefer-package-import")
            .replace(
                "  layout/module-name-convention: on",
                "  layout/forbidden-module-name: on\n  layout/forbidden-private-module: on",
            )
            .replace(
                "  visibility/prefer-private-symbol: on",
                "  visibility/internal-public-member: on\n"
                "  visibility/internal-public-module-symbol: on\n"
                "  visibility/internal-public-attribute: on\n"
                "  visibility/test-only-public-function: on\n"
                "  visibility/test-only-public-attribute: on",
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
            roots = install(
                repo,
                revisions(args.base, args.candidate, release=args.release),
                parent=args.installations or parent,
                env=isolated_env(repo),
                wheels=args.wheels,
            )
            smelts = {name: executable(root) for name, root in roots.items()}
            self_roots = shared_sources(
                roots, smelts, parent=args.installations or parent
            )
        corpora = {}
        duplicate_functions = {}
        project_by_policy: dict[tuple[int, str], Path] = {}
        for name, smelt in smelts.items():
            version, policy = _policy(smelt)
            project = project_by_policy.setdefault(
                (version, policy), parent / f"project-{len(project_by_policy)}"
            )
            corpus = project / "corpus"
            groups = project / "duplicate-functions"
            if not project.exists():
                corpus.mkdir(parents=True)
                write_corpus(corpus, args.modules, version=version, policy=policy)
                write_duplicate_functions(groups, version=version)
            corpora[name] = corpus
            duplicate_functions[name] = groups
        times, profiles = benchmark(
            smelts,
            self_roots,
            corpora,
            duplicate_functions=duplicate_functions,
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
    (root / "smelt.yml").write_text(policy.format(version=version), encoding="utf-8")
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


def write_duplicate_functions(root: Path, *, version: int) -> None:
    package = root / "handlers"
    package.mkdir(parents=True)
    (root / "smelt.yml").write_text(
        f"version: {version}\n"
        "project: {root_packages: [handlers]}\n"
        "rules: {complexity/duplicate-function: on}\n",
        encoding="utf-8",
    )
    (package / "__init__.py").touch()
    for module in range(30):
        functions = [
            f"def handle_{group}(event, queue):\n"
            f"    priority = event.priority + {group}\n"
            "    queue.put(event, priority)\n"
            "    return priority"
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
    duplicate_functions: dict[str, Path],
    repeats: int,
) -> tuple[dict[str, dict[str, list[float]]], dict[str, dict[str, str]]]:
    env = {**os.environ}
    env.pop("SMELT_PROFILE", None)
    profiled = {**env, "SMELT_PROFILE": "1"}
    times: dict[str, dict[str, list[float]]] = {}
    profiles: dict[str, dict[str, str]] = {}
    for name, smelt in smelts.items():
        verify_duplicate_functions(smelt, duplicate_functions[name])
    for workload, (roots, args, edits) in workloads(
        self_roots, corpora, duplicate_functions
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


def verify_duplicate_functions(smelt: Path, root: Path) -> None:
    result = subprocess.run(
        [
            str(smelt),
            "check",
            "--select",
            "complexity/duplicate-function",
            "--format",
            "json",
        ],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode not in CHECK_EXIT_CODES:
        raise RuntimeError(
            f"{smelt} could not check duplicate functions: {result.stderr!r}"
        )
    groups = sorted(
        item["expected"]["count"]
        for item in json.loads(result.stdout)["violations"]
        if item["rule"] == "complexity/duplicate-function"
    )
    if groups != [30] * 240:
        raise RuntimeError(
            f"{smelt} reported unexpected duplicate function counts: {groups}"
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
    if completed.returncode not in CHECK_EXIT_CODES:
        output = (completed.stdout + completed.stderr).decode(errors="replace")
        raise RuntimeError(f"{smelt} {args} failed in {cwd}:\n{output}")
    return elapsed, completed.stderr.decode(errors="replace")


def _layer_rows(version: int, *, split: bool) -> str:
    placement = "root_path" if version >= _NAMED_PLACEMENTS else "path"
    rows = []
    for index, layer in enumerate(_LAYERS):
        targets = ", ".join(_LAYERS[:index])
        if split:
            rows.append(f"    {layer}: [{targets}]")
        else:
            rows.append(
                f"    {layer}:\n      {placement}: {layer}\n      may_depend_on: [{targets}]"
            )
    if split:
        rows.append("  root_paths:")
        rows.extend(f"    {layer}: {layer}" for layer in _LAYERS)
    return "\n".join(rows)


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
    duplicate_functions: dict[str, Path],
) -> dict[str, _Workload]:
    return {
        "self: strict full check": _Workload(self_roots, [*SELF_CHECK]),
        "synthetic: full check": _Workload(corpora, ["check"]),
        CONTEXT: _Workload(corpora, ["context", "corpus/engine/module_planned.py"]),
        DUPLICATE_FUNCTIONS: _Workload(
            duplicate_functions,
            [
                "check",
                "--select",
                "complexity/duplicate-function",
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
