import os
import statistics
import sys
from pathlib import Path

CONTEXT = "synthetic: context of a planned module"
PARAMETER_GROUPS = "synthetic: overlapping parameter groups"
CHECK_BUDGETS = {
    "self: strict full check": 0.50,
    "synthetic: full check": 0.35,
    CONTEXT: 0.10,
    PARAMETER_GROUPS: 0.25,
    "synthetic: staged edit": 0.60,
    "synthetic: changed edit": 0.60,
}
HOOK_BUDGETS = {
    "strict full check after test edit": 0.50,
    "test body": 1.40,
    "rule implementation": 1.40,
    "core implementation": 1.40,
}


def revisions(base: str, candidate: str, *, release: str | None) -> dict[str, str]:
    result = {"base": base}
    if release is not None:
        result["release"] = release
    result["candidate"] = candidate
    return result


def sample_order(names: list[str], sample: int) -> list[str]:
    offset = sample % len(names)
    return names[offset:] + names[:offset]


def publish(table: str, failures: list[str], *, enforce: bool = True) -> None:
    sys.stdout.write(table)
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary_path).open("a", encoding="utf-8") as output:
            output.write(table)
    if failures and enforce:
        sys.exit("Latency regression: " + ", ".join(failures))


def summarize(
    times: dict[str, dict[str, list[float]]],
    names: list[str],
    *,
    hooks: bool,
    compare_release: bool,
) -> tuple[str, list[str]]:
    title = "Staged edit latency" if hooks else "Check latency"
    budgets = HOOK_BUDGETS if hooks else CHECK_BUDGETS
    margins = {names[0]: (0.25, 0.35 if hooks else 0.10)}
    if compare_release:
        margins["release"] = (0.15, 0.10 if hooks else 0.02)
    columns = [*names, "Budget", *(f"vs {name}" for name in margins)]
    lines = [
        f"## {title}",
        "",
        "Median seconds per workload.",
        "",
        "| Workload | " + " | ".join(columns) + " |",
        "| --- |" + " ---: |" * len(columns),
    ]
    failures = []
    for workload, samples in times.items():
        medians = {name: statistics.median(samples[name]) for name in names}
        candidate = medians[names[-1]]
        budget = budgets[workload]
        cells = [f"{value:.3f}" for value in [*medians.values(), budget]]
        if candidate > budget:
            failures.append(f"{workload} exceeds {budget:.3f}s budget")
        for name, (ratio, minimum) in margins.items():
            baseline = medians[name]
            change = candidate - baseline
            cells.append(f"{change:+.3f} s ({change / baseline:+.1%})")
            threshold = max(baseline + minimum, baseline * (1 + ratio))
            if candidate > round(threshold, 9):
                failures.append(f"{workload} regressed against {name}")
        lines.append(f"| {workload} | " + " | ".join(cells) + " |")
    lines.extend(["", *(f"- {failure}" for failure in failures)])
    return "\n".join(lines) + "\n", failures
