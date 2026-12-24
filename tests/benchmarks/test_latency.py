from pathlib import Path

import pytest

from scripts.benchmarks.latency import publish, revisions, sample_order, summarize


def test_three_revisions_rotate_through_all_positions() -> None:
    refs = revisions("main", "HEAD", release="v0.30.0")

    assert refs == {"base": "main", "release": "v0.30.0", "candidate": "HEAD"}
    assert [sample_order(list(refs), i) for i in range(3)] == [
        ["base", "release", "candidate"],
        ["release", "candidate", "base"],
        ["candidate", "base", "release"],
    ]


@pytest.mark.parametrize(
    ("workload", "hooks", "limit"),
    [
        ("self: strict full check", False, 0.50),
        ("synthetic: full check", False, 0.35),
        ("synthetic: context of a planned module", False, 0.10),
        ("synthetic: staged edit", False, 0.60),
        ("synthetic: changed edit", False, 0.60),
        ("synthetic: overlapping parameter groups", False, 0.25),
        ("strict full check after test edit", True, 0.50),
        ("test body", True, 1.40),
        ("rule implementation", True, 1.40),
        ("core implementation", True, 1.40),
    ],
)
def test_budget_blocks_drift_even_when_all_revisions_are_equally_slow(
    workload: str, hooks: bool, limit: float
) -> None:
    samples = {name: [limit + 0.001] for name in ("base", "release", "candidate")}

    _, failures = summarize(
        {workload: samples}, list(samples), hooks=hooks, compare_release=True
    )

    assert failures == [f"{workload} exceeds {limit:.3f}s budget"]


def test_median_at_budget_passes_despite_outlier_without_a_release() -> None:
    samples = {"base": [0.26], "candidate": [1.50, 0.35, 0.34]}

    table, failures = summarize(
        {"synthetic: full check": samples},
        list(samples),
        hooks=False,
        compare_release=False,
    )

    assert failures == []
    assert "0.260 | 0.350 | 0.350" in table
    assert "release" not in table


@pytest.mark.parametrize(
    ("workload", "hooks", "seconds", "reference"),
    [
        pytest.param(
            "synthetic: full check",
            False,
            (0.27, 0.24, 0.29),
            "release",
            id="check-release",
        ),
        pytest.param(
            "synthetic: full check", False, (0.18, 0.28, 0.30), "base", id="check-base"
        ),
        pytest.param(
            "test body", True, (1.12, 1.00, 1.18), "release", id="hook-release"
        ),
        pytest.param("test body", True, (0.72, 1.09, 1.12), "base", id="hook-base"),
    ],
)
def test_either_reference_can_independently_block_a_change(
    workload: str,
    hooks: bool,
    seconds: tuple[float, float, float],
    reference: str,
) -> None:
    base, release, candidate = seconds
    samples = {"base": [base], "release": [release], "candidate": [candidate]}

    _, failures = summarize(
        {workload: samples}, list(samples), hooks=hooks, compare_release=True
    )

    assert failures == [f"{workload} regressed against {reference}"]


def test_job_writes_failure_to_summary_before_exiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    samples = {"base": [0.27], "release": [0.24], "candidate": [0.29]}

    table, failures = summarize(
        {"synthetic: full check": samples},
        list(samples),
        hooks=False,
        compare_release=True,
    )
    with pytest.raises(SystemExit, match="regressed against release"):
        publish(table, failures)

    assert "- synthetic: full check regressed against release" in summary.read_text(
        encoding="utf-8"
    )


def test_small_absolute_changes_to_fast_rules_are_tolerated() -> None:
    samples = {"base": [0.010], "release": [0.011], "candidate": [0.016]}

    _, failures = summarize(
        {"synthetic: overlapping parameter groups": samples},
        list(samples),
        hooks=False,
        compare_release=True,
    )

    assert failures == []


def test_release_percentage_must_be_exceeded_even_above_the_time_margin() -> None:
    samples = {"base": [0.22], "release": [0.20], "candidate": [0.23]}

    _, failures = summarize(
        {"synthetic: full check": samples},
        list(samples),
        hooks=False,
        compare_release=True,
    )

    assert failures == []
