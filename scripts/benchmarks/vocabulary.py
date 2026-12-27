import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median

from .check import run_command, write_corpus
from .latency import sample_order
from .sources import executable

_POLICY = """\
version: {version}
project: {{root_packages: [corpus]}}
extensions: [.smelt/words.py]
rules:
  complexity/excess-positional-parameters: {{max: 3}}
"""
_DECLARATIONS = """\
from smelt.rules import forbid, identifiers, modules, strings

forbid("project/domain-names",
       identifiers.containing_words("portfolio", "held_symbols", "etf").in_package("corpus"),
       hint="Move the field.")
forbid("project/domain-text",
       strings.containing_words("watchlist", "etfs").in_package("corpus"),
       hint="Inject the prompt.")
forbid("project/domain-modules",
       modules.containing_words("portfolio", "watchlist").in_package("corpus"),
       hint="Move the module.")
"""
_BASE = "complexity/excess-positional-parameters"
_RULES = ("project/domain-names", "project/domain-text", "project/domain-modules")
_ARGS = ["check", "--format", "json", "--select"]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Measure the cost of three project vocabulary rules."
    )
    parser.add_argument("--smelt", type=Path, default=executable(Path.cwd()))
    parser.add_argument("--modules", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=15)
    args = parser.parse_args()
    if min(args.modules, args.repeats) < 1:
        parser.error("modules and repeats must be positive")
    with tempfile.TemporaryDirectory() as directory:
        times = _measure(
            args.smelt.resolve(),
            Path(directory),
            modules=args.modules,
            repeats=args.repeats,
        )
    sys.stdout.write(f"{json.dumps({'median_ms': times})}\n")


def _measure(
    smelt: Path, root: Path, *, modules: int, repeats: int
) -> dict[str, float]:
    write_corpus(root, modules, version=5, policy=_POLICY)
    (root / ".smelt").mkdir()
    (root / ".smelt/words.py").write_text(_DECLARATIONS, encoding="utf-8")
    _verify(smelt, root)
    selectors = {"baseline": _BASE, "vocabulary": ",".join((_BASE, *_RULES))}
    samples: dict[str, list[float]] = {name: [] for name in selectors}
    phases = []
    env = {**os.environ, "SMELT_PROFILE": "1"}
    for iteration in range(repeats + 1):
        for name in sample_order(list(selectors), iteration):
            elapsed, profile = run_command(
                smelt, root, [*_ARGS, selectors[name]], env=env
            )
            if iteration:
                samples[name].append(elapsed * 1000)
                if name == "vocabulary":
                    phases.append(_project_time(profile))
    medians = {name: median(times) for name, times in samples.items()}
    return {
        **medians,
        "delta": medians["vocabulary"] - medians["baseline"],
        "project_rules": median(phases),
    }


def _verify(smelt: Path, root: Path) -> None:
    probe = root / "corpus" / "portfolio.py"
    probe.write_text('heldSymbols = "watchlist"\n', encoding="utf-8")
    result = subprocess.run(
        [str(smelt), *_ARGS, ",".join(_RULES)],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 1 or sorted(
        finding["rule"] for finding in json.loads(result.stdout)["violations"]
    ) != sorted(_RULES):
        raise RuntimeError(
            f"Expected one hit per selector: {result.stdout!r} {result.stderr!r}"
        )
    probe.unlink()


def _project_time(profile: str) -> float:
    for line in profile.splitlines():
        if line.startswith("smelt profile:") and line.endswith(" project rules"):
            return float(line.split()[3])
    raise RuntimeError(f"No project rules phase in the native profile: {profile}")


if __name__ == "__main__":
    main()
