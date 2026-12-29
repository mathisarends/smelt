import argparse
import os
import random
import re
import sys
import tempfile
from pathlib import Path

from .cases import (
    DORMANT_BASE,
    LISTS_BASE,
    SINGLE,
    WORKSPACE_MEMBER,
    WORKSPACE_ROOT,
    Case,
    composed_cases,
    dump,
    single_cases,
    workspace_cases,
)
from .differences import first_difference, has_python_label, labeled_difference
from .results import native_result, python_result

_WORKSPACE_PYPROJECT = """\
[project]
name = "root"
version = "0"

[tool.uv.workspace]
members = ["packages/*"]
exclude = ["packages/skipped"]
"""
_MEMBER_PACKAGES = (
    "app/__init__.py",
    "packages/a/src/a/__init__.py",
    "packages/a/src/a/core/__init__.py",
    "packages/b/b/__init__.py",
    "packages/skipped/s/__init__.py",
    "tests/test_root.py",
    "packages/a/tests/test_a.py",
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare the Rust config loader with the Python loader, case by case."
    )
    parser.add_argument("projects", nargs="*", type=Path)
    parser.add_argument("--cases", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=20261123)
    parser.add_argument("--show", type=int, default=12)
    parser.add_argument(
        "--native",
        type=Path,
        default=Path(sys.executable).with_name(
            "smelt.exe" if os.name == "nt" else "smelt"
        ),
    )
    args = parser.parse_args()
    native = args.native.resolve()
    tally = _Tally(limit=args.show)
    with tempfile.TemporaryDirectory(prefix="smelt-config-parity-") as temporary:
        temporary_root = Path(temporary)
        root = temporary_root.resolve()
        single = _project(
            root / "single",
            {
                "app/__init__.py": "",
                "architecture.smelt": (
                    "root app\nfeatures units\nlayers {\n api -> []\n use -> api\n}\n"
                    "between features { use -> api }\ndependencies { orders -> items }\n"
                    "public { feature * -> api }\nexternal { use -> pydantic }\n"
                    "composition { main }\nwiring { units.*.provider }\n"
                ),
                "invalid.smelt": "root app\nlayers { api -> missing }\n",
            },
        )
        for case in single_cases(
            random.Random(args.seed),  # noqa: S311 -- A reproducible sample, not a secret.
            args.cases,
        ):
            tally.compare(single, case, native)
        workspace = _project(
            root / "workspace",
            {
                **dict.fromkeys(_MEMBER_PACKAGES, ""),
                "pyproject.toml": _WORKSPACE_PYPROJECT,
                "smelt.yml": dump(WORKSPACE_ROOT),
                "packages/a/smelt.yml": dump(WORKSPACE_MEMBER),
                "packages/a/layout.smelt": "root a\nlayers { core -> [] }\n",
            },
        )
        for case in workspace_cases(
            random.Random(args.seed + 1),  # noqa: S311 -- A reproducible sample, not a secret.
            args.cases,
        ):
            tally.compare(workspace, case, native)
        composed = _project(
            root / "composed",
            {
                "app/__init__.py": "",
                "base.yml": dump(SINGLE),
                "policies/layers.yml": "architecture: graph.smelt\n",
                "policies/graph.smelt": (
                    "root app\nfeatures units\nlayers { api -> [] }\n"
                    "dependencies { orders -> items }\n"
                ),
                "dormant.yml": dump(DORMANT_BASE),
                "lists.yml": dump(LISTS_BASE),
            },
        )
        for case in composed_cases(
            random.Random(args.seed + 2),  # noqa: S311 -- A reproducible sample, not a secret.
            args.cases // 3,
        ):
            tally.compare(composed, case, native)
    for project in args.projects:
        path = project.resolve() / "smelt.yml"
        tally.compare(
            project.resolve(),
            Case(f"project {project.name}", "smelt.yml", path.read_text("utf-8")),
            native,
            restore=False,
        )
    _emit(tally.summary())
    return 1 if tally.different else 0


def _emit(line: str) -> None:
    sys.stdout.write(f"{line}\n")


def _project(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


class _Tally:
    def __init__(self, *, limit: int) -> None:
        self._limit = limit
        self._total = 0
        self._same = 0
        self._valid = 0
        self._labeled = 0
        self._crashed = 0
        self.different = 0

    def compare(
        self, root: Path, case: Case, native: Path, *, restore: bool = True
    ) -> None:
        path = root / case.file
        original = path.read_bytes() if restore and path.exists() else None
        try:
            if restore:
                path.write_bytes(case.text.encode("utf-8"))
            expected = python_result(path)
            actual = native_result(path, native)
        finally:
            if restore:
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)
        self._total += 1
        if expected.get("crash"):
            self._crashed += 1
            if actual.get("ok"):
                self._report(case, "python crashed, rust accepted the file")
            return
        if not expected["ok"] and not actual["ok"]:
            python_error = _normalized(str(expected["error"]))
            rust_error = _normalized(str(actual["error"]))
            expected["error"] = python_error
            actual["error"] = rust_error
            if has_python_label(python_error):
                difference = labeled_difference(python_error, rust_error)
                if difference is None:
                    self._labeled += 1
                else:
                    self._report(case, difference)
                return
        difference = first_difference(expected, actual)
        if difference is None:
            self._same += 1
            self._valid += bool(expected["ok"])
            return
        self._report(case, difference)

    def summary(self) -> str:
        return (
            f"{self._total} cases: {self._same} identical ({self._valid} valid), "
            f"{self._labeled} with Python-only union labels, "
            f"{self._crashed} where Python crashed, {self.different} different"
        )

    def _report(self, case: Case, difference: str) -> None:
        self.different += 1
        if self.different <= self._limit:
            _emit(f"DIFFERENT {case.label}\n  {difference}")


def _normalized(message: str) -> str:
    message = re.sub(r"/blob/[^/]+/docs/upgrading", "/blob/REF/docs/upgrading", message)
    message = re.sub(r"invalid YAML:.*", "invalid YAML", message, flags=re.DOTALL)
    message = re.sub(r"(cannot read [^\n]*?): [^\n]*", r"\1", message)
    return re.sub(
        r"cannot discover workspace from pyproject\.toml: .*",
        "cannot discover workspace",
        message,
    )


if __name__ == "__main__":
    raise SystemExit(main())
