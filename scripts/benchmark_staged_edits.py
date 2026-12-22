"""Time the repository's complete pre-commit chain on fresh staged Python edits."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from benchmark_installs import command, git, install, isolated_env
from benchmark_latency import report, revisions, sample_order

# Change executable Python in existing, independently passing files. A missing
# anchor is a broken workload and must fail rather than time an unchanged check.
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


def benchmark(
    args: argparse.Namespace, parent: Path
) -> dict[str, dict[str, list[float]]]:
    repo = Path(__file__).resolve().parents[1]
    env = isolated_env(repo)
    hooks = ["uv", "run", "--frozen", "prek", "run"]
    roots = install(
        repo,
        revisions(args.base, args.candidate, release=args.release),
        parent=parent,
        env=env,
        wheels=args.wheels,
    )
    full_check: dict[str, list[float]] = {name: [] for name in roots}
    times = {"strict full check after test edit": full_check}
    for scenario, (path, anchor, replacement) in _EDITS.items():
        samples: dict[str, list[float]] = {name: [] for name in roots}
        times[scenario] = samples
        originals = {name: (root / path).read_bytes() for name, root in roots.items()}
        for i in range(args.repeats + 1):
            for name in sample_order(list(roots), i):
                root = roots[name]
                original = originals[name]
                if original.count(anchor.encode()) != 1:
                    raise ValueError(f"Expected one {anchor!r} in {name}/{path}")
                (root / path).write_bytes(
                    original.replace(
                        anchor.encode(), replacement.format(i + 3).encode()
                    )
                )
                git(root, "add", "--", path)
                start = time.perf_counter()
                command(root, hooks, env=env)
                elapsed = time.perf_counter() - start
                if i:
                    samples[name].append(elapsed)
                sys.stdout.write(f"{scenario}, {name}, sample {i}: {elapsed:.2f}s\n")
                sys.stdout.flush()
                if scenario == "test body":
                    start = time.perf_counter()
                    command(
                        root,
                        [
                            "uv",
                            "run",
                            "--frozen",
                            "smelt",
                            "check",
                            "--strict-coverage",
                            "--fail-on",
                            "warning",
                        ],
                        env=env,
                    )
                    if i:
                        full_check[name].append(time.perf_counter() - start)
        for root in roots.values():
            git(
                root,
                "restore",
                "--source=HEAD",
                "--staged",
                "--worktree",
                "--",
                path,
            )
    return times


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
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
    report(
        samples,
        list(samples["test body"]),
        hooks=True,
        compare_release=args.release is not None,
    )


if __name__ == "__main__":
    main()
