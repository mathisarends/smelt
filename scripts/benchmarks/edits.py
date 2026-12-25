from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .installs import command, git, install, isolated_env
from .latency import publish, revisions, sample_order, summarize
from .sources import CHECK_EXIT_CODES, SELF_CHECK, executable, shared_sources

_EDITS = {
    "test body": (
        "tests/engine/test_git_source.py",
        '"app/service.py": "VALUE = 1\\n"',
        '"app/service.py": "VALUE = {}\\n"',
    ),
    "rule implementation": (
        "smelt/rules/testing/location.py",
        "depth += 1",
        "depth += {}",
    ),
    "core implementation": ("smelt/config/errors.py", "cutoff=0.6)", "cutoff=0.6{})"),
}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Time the repository's complete pre-commit chain on fresh staged Python edits."
    )
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument(
        "--release", help="also compare against this published revision"
    )
    parser.add_argument("--repeats", type=int, default=5)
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
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    with tempfile.TemporaryDirectory(prefix="smelt-hook-edits-") as temporary:
        samples = benchmark(args, args.installations or Path(temporary))
    args.output.write_text(json.dumps(samples, indent=2) + "\n", encoding="utf-8")
    table, failures = summarize(
        samples,
        list(samples["test body"]),
        hooks=True,
        compare_release=args.release is not None,
    )
    publish(table, failures)


def benchmark(
    args: argparse.Namespace, parent: Path
) -> dict[str, dict[str, list[float]]]:
    repo = Path(__file__).resolve().parents[2]
    env = isolated_env(repo)
    hooks = ["uv", "run", "--frozen", "prek", "run"]
    roots = install(
        repo,
        revisions(args.base, args.candidate, release=args.release),
        parent=parent,
        env=env,
        wheels=args.wheels,
    )
    smelts = {name: executable(root) for name, root in roots.items()}
    sources = shared_sources(roots, smelts, parent=parent)
    times = {
        "strict full check after test edit": _time_full_checks(
            roots, sources, repeats=args.repeats, env=env
        )
    }
    for scenario in _EDITS:
        samples: dict[str, list[float]] = {name: [] for name in roots}
        times[scenario] = samples
        for i in range(args.repeats + 1):
            for name in sample_order(list(roots), i):
                root = roots[name]
                _stage_edit(root, scenario, i)
                start = time.perf_counter()
                command(root, hooks, env=env)
                elapsed = time.perf_counter() - start
                if i:
                    samples[name].append(elapsed)
                sys.stdout.write(f"{scenario}, {name}, sample {i}: {elapsed:.2f}s\n")
                sys.stdout.flush()
        for root in roots.values():
            _restore(root, scenario)
    return times


def _time_full_checks(
    roots: dict[str, Path],
    sources: dict[str, Path],
    *,
    repeats: int,
    env: dict[str, str],
) -> dict[str, list[float]]:
    samples: dict[str, list[float]] = {name: [] for name in roots}
    for i in range(repeats + 1):
        for name in sample_order(list(roots), i):
            _stage_edit(sources[name], "test body", i)
            check = ["uv", "run", "--frozen", "--project", str(roots[name]), "smelt"]
            start = time.perf_counter()
            command(
                sources[name],
                [*check, *SELF_CHECK],
                env=env,
                exit_codes=CHECK_EXIT_CODES,
            )
            if i:
                samples[name].append(time.perf_counter() - start)
    for source in sources.values():
        _restore(source, "test body")
    return samples


def _stage_edit(root: Path, scenario: str, sample: int) -> None:
    path, anchor, replacement = _EDITS[scenario]
    original = subprocess.check_output(["git", "show", f"HEAD:{path}"], cwd=root)  # noqa: S607 -- Use Git from PATH, like the hooks under measurement.
    if original.count(anchor.encode()) != 1:
        raise ValueError(f"Expected one {anchor!r} in {root}/{path}")
    edited = original.replace(anchor.encode(), replacement.format(sample + 3).encode())
    (root / path).write_bytes(edited)
    git(root, "add", "--", path)


def _restore(root: Path, scenario: str) -> None:
    path, _, _ = _EDITS[scenario]
    git(root, "restore", "--source=HEAD", "--staged", "--worktree", "--", path)


if __name__ == "__main__":
    main()
