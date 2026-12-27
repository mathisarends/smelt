import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path


def test_vocabulary_benchmark_runs_all_selectors() -> None:
    smelt = Path(sysconfig.get_path("scripts")) / (
        "smelt.exe" if os.name == "nt" else "smelt"
    )
    output = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "scripts.benchmarks.vocabulary",
            "--smelt",
            str(smelt),
            "--modules",
            "3",
            "--repeats",
            "1",
        ],
        timeout=120,
    )
    times = json.loads(output)["median_ms"]
    assert times["baseline"] > 0
    assert times["vocabulary"] > 0
    assert times["delta"] == times["vocabulary"] - times["baseline"]
    assert 0 <= times["project_rules"] <= times["vocabulary"]
