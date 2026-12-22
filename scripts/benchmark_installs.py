"""Disposable installations of Smelt revisions for the benchmark scripts."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def git(root: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603
        [  # noqa: S607 - use Git from PATH, like the hooks under measurement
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


def command(root: Path, args: list[str], *, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(  # noqa: S603 - fixed benchmark commands
        args,
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    output = completed.stdout.decode(errors="replace")
    if completed.returncode:
        raise RuntimeError(f"{args} failed in {root}:\n{output}")
    return output.strip()


def isolated_env(repo: Path) -> dict[str, str]:
    """The environment for installations that share this checkout's tool caches."""
    env = {
        **os.environ,
        "UV_CACHE_DIR": command(repo, ["uv", "cache", "dir"]),
        "UV_PYTHON_INSTALL_DIR": command(repo, ["uv", "python", "dir"]),
        # Asking prek installs this checkout first, which compiles its native client.
        "PREK_HOME": os.environ.get("PREK_HOME")
        or command(repo, ["uv", "run", "--frozen", "prek", "cache", "dir"]),
    }
    # `install` puts a built wheel in place of the editable project; without this,
    # every `uv run` in a hook would compile the project again.
    env["UV_NO_SYNC"] = "1"
    env.pop("UV_PROJECT_ENVIRONMENT", None)
    env.pop("VIRTUAL_ENV", None)
    return env


def _wheel(root: Path, folder: Path, *, env: dict[str, str]) -> Path:
    """The wheel of the checkout at `root`, built unless `folder` holds it."""
    if not list(folder.glob("*.whl")):
        command(root, ["uv", "build", "--wheel", "--out-dir", str(folder)], env=env)
    [wheel] = folder.glob("*.whl")
    return wheel


def install(
    repo: Path,
    revisions: dict[str, str],
    *,
    parent: Path,
    env: dict[str, str],
    wheels: Path | None = None,
) -> dict[str, Path]:
    """A clone of `repo` with an environment at each named revision, below `parent`.

    Clones an earlier benchmark left there are reused, and so are wheels in
    `wheels`, which has one folder per commit.
    """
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
        wheel = _wheel(root, (wheels or parent / "wheels").resolve() / sha, env=env)
        command(root, ["uv", "sync", "--frozen", "--no-install-project"], env=env)
        command(root, ["uv", "pip", "install", "--no-deps", str(wheel)], env=env)
        sys.stdout.write(f"{name}: {sha}\n")
        sys.stdout.flush()
    return roots
