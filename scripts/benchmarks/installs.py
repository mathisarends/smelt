from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def install(
    repo: Path,
    revisions: dict[str, str],
    *,
    parent: Path,
    env: dict[str, str],
    wheels: Path | None = None,
) -> dict[str, Path]:
    wheel_cache = parent / "wheels" if wheels is None else wheels
    roots = {name: parent / name for name in revisions}
    for name, revision in revisions.items():
        root = roots[name]
        sha = command(repo, ["git", "rev-parse", "--verify", f"{revision}^{{commit}}"])
        if root.exists():
            installed = command(root, ["git", "rev-parse", "HEAD"])
            if installed != sha:
                raise ValueError(f"{root} holds {installed}, expected {sha}")
            continue
        git(repo, "clone", "--quiet", "--shared", "--no-checkout", str(repo), str(root))
        git(root, "checkout", "--quiet", "--detach", sha)
        wheel = _wheel(root, wheel_cache.resolve() / sha, env=env)
        command(root, ["uv", "sync", "--frozen", "--no-install-project"], env=env)
        command(root, ["uv", "pip", "install", "--no-deps", str(wheel)], env=env)
        sys.stdout.write(f"{name}: {sha}\n")
        sys.stdout.flush()
    return roots


def git(root: Path, *args: str) -> None:
    subprocess.run(
        [  # noqa: S607 -- Use Git from PATH, like the hooks under measurement.
            "git",
            "-c",
            "user.name=benchmark",
            "-c",
            "user.email=benchmark@example.invalid",
            *args,
        ],
        cwd=root,
        capture_output=True,
        check=True,
    )


def isolated_env(repo: Path) -> dict[str, str]:
    env = {
        **os.environ,
        "UV_NO_SYNC": "1",
        "UV_CACHE_DIR": command(repo, ["uv", "cache", "dir"]),
        "UV_PYTHON_INSTALL_DIR": command(repo, ["uv", "python", "dir"]),
        "PREK_HOME": os.environ.get("PREK_HOME")
        or command(repo, ["uv", "run", "--frozen", "prek", "cache", "dir"]),
    }
    env.pop("UV_PROJECT_ENVIRONMENT", None)
    env.pop("VIRTUAL_ENV", None)
    return env


def command(
    root: Path,
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    exit_codes: tuple[int, ...] = (0,),
) -> str:
    completed = subprocess.run(
        args,
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    output = completed.stdout.decode(errors="replace")
    if completed.returncode not in exit_codes:
        raise RuntimeError(f"{args} failed in {root}:\n{output}")
    return output.strip()


def _wheel(root: Path, folder: Path, *, env: dict[str, str]) -> Path:
    if not list(folder.glob("*.whl")):
        command(root, ["uv", "build", "--wheel", "--out-dir", str(folder)], env=env)
    [wheel] = folder.glob("*.whl")
    return wheel
