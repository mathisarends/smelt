from __future__ import annotations

import json
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


RULE = "architecture/forbidden-local-import"
ONLY = CheckOptions(select=(RULE,))
CONFIG = """\
version: 5
project: {root_packages: [app]}
architecture:
  optional_imports:
    default_entries: [app.cli]
    extras:
      plot: {imports: [matplotlib]}
"""


def _project(root: Path, source: str) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/cli.py": source,
            "app/chart.py": "from matplotlib import pyplot\n",
            "app/plot.py": "from .chart import draw\n",
            "app/ordinary.py": "import os\n",
        },
    )


@pytest.mark.parametrize(
    ("path", "statement"),
    [
        ("tests/test_chart.py", "import plot_vendor.chart"),
        ("tests/support.py", "from plot_vendor import chart"),
    ],
)
def test_extra_imported_only_in_tests_is_known_without_installing_it(
    tmp_path: Path, path: str, statement: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG.replace(
                "[matplotlib]", "[plot_vendor.chart, plot_vendor.charts]"
            )
            + f"rules: {{{RULE}: on}}\n",
            "app/__init__.py": "",
            "app/cli.py": "",
            path: f"def render():\n    {statement}\n",
        },
    )

    report = check(root).report

    assert report.violations == ()
    assert [d.key for d in report.configuration_diagnostics] == [
        "architecture.optional_imports.plot.imports[1]"
    ]


def test_local_extra_direct_and_through_an_eager_adapter(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        def main():
            from .chart import draw
            from app import plot
            import app.plot as plotting
            from matplotlib import pyplot
            import matplotlib.colors
        """,
    )
    selected = CheckOptions(select=(RULE, "architecture/eager-optional-import"))

    assert violations(root, selected) == []

    write_project(root, {"app/cli.py": "from .chart import draw\n"})
    [finding] = violations(root, selected)
    assert finding.code == "architecture/eager-optional-import"
    assert [link.imported for link in finding.import_chain] == [
        "app.chart",
        "matplotlib",
    ]


@pytest.mark.parametrize(
    "body",
    [
        "if TYPE_CHECKING:\n    import matplotlib",
        "try:\n    import matplotlib\nexcept ImportError:\n    pass",
        "def draw():\n    import matplotlib",
        "if enabled:\n    import matplotlib",
        "import matplotlib_extra",
        "from . import plot",
    ],
)
def test_a_deferred_or_unrelated_dependency_is_not_an_explanation(
    tmp_path: Path, body: str
) -> None:
    root = _project(tmp_path, "def main():\n    from .chart import draw\n")
    write_project(root, {"app/chart.py": body + "\n"})

    [finding] = violations(root, ONLY)

    assert (finding.path, finding.line, finding.column) == ("app/cli.py", 2, 5)


def test_named_lazy_export_only_loads_its_own_adapter(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        import app.api
        from app.api import always
        def chart():
            from app.api import draw
            from app.api import always
            from app import api
        """,
    )
    write_project(
        root,
        {
            "app/api/__init__.py": """\
                from typing import TYPE_CHECKING
                from ..ordinary import always
                if TYPE_CHECKING:
                    from ..chart import draw
                __all__ = ["draw", "always"]
                def __getattr__(name: str):
                    if name == "draw":
                        from ..chart import draw as plot
                        return plot
                    raise AttributeError(name)
            """,
        },
    )
    selected = CheckOptions(select=(RULE, "architecture/eager-optional-import"))

    findings = violations(root, selected)

    assert [(v.rule, v.line) for v in findings] == [(RULE, 5), (RULE, 6)]
    write_project(root, {"app/cli.py": "import app.api\nfrom app.api import draw\n"})
    [finding] = violations(root, selected)
    assert (finding.code, finding.line) == ("architecture/eager-optional-import", 2)
    assert [link.imported for link in finding.import_chain] == [
        "app.api",
        "app.chart",
        "matplotlib",
    ]


def test_from_import_through_a_match_handler_loads_the_adapter(tmp_path: Path) -> None:
    root = _project(tmp_path, "def main():\n    from app.api import draw\n")
    write_project(
        root,
        {
            "app/api.py": """\
                __all__ = ["draw", "other"]
                def __getattr__(name):
                    match name:
                        case "draw":
                            from .chart import draw
                            return draw
                        case "other" if enabled:
                            from .chart import draw
                            return draw
                    raise AttributeError(name)
            """,
        },
    )
    assert violations(root, ONLY) == []
    write_project(root, {"app/cli.py": "def main():\n    from app.api import other\n"})
    [finding] = violations(root, ONLY)
    assert finding.path == "app/cli.py"


@pytest.mark.parametrize(
    "statement",
    ["return other", "return draw()"],
    ids=["different-value", "dynamic"],
)
def test_getattr_must_forward_the_exact_import(tmp_path: Path, statement: str) -> None:
    root = _project(tmp_path, "def main():\n    from app.api import draw\n")
    write_project(
        root,
        {
            "app/api.py": (
                "__all__ = ['draw']\n"
                "def __getattr__(name):\n"
                "    if name == 'draw':\n"
                "        from .chart import draw\n"
                f"        {statement}\n"
                "    raise AttributeError(name)\n"
            )
        },
    )
    [finding] = violations(root, ONLY)
    assert finding.path == "app/cli.py"


def test_checks_every_target_and_only_excuses_deferred_loads(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        class Eager:
            import matplotlib
        def draw():
            import matplotlib, os
            from app import plot, ordinary
            class Deferred:
                import matplotlib
        """,
    )

    found = violations(root, ONLY)

    assert [v.line for v in found] == [2, 4, 5]
    assert "os" in found[1].message
    assert "app.ordinary" in found[2].message


@pytest.mark.parametrize(
    "statement",
    [
        "    import logging  # smelt: ignore[architecture/forbidden-local-import] -- keep CLI help fast\n",
        "    # smelt: ignore-next[architecture/forbidden-local-import] -- keep CLI help fast\n"
        "    from .ordinary import render\n",
        "    from .ordinary import (\n"
        "        render as page,  # smelt: ignore[architecture/forbidden-local-import] -- keep CLI help fast\n"
        "    )\n",
    ],
    ids=["inline", "above", "ruff-wrapped"],
)
def test_a_reason_can_explain_a_real_startup_boundary(
    tmp_path: Path, statement: str
) -> None:
    root = _project(
        tmp_path,
        "def main():\n" + statement,
    )

    assert (
        violations(root, CheckOptions(select=(RULE, "meta/unused-suppression"))) == []
    )


@pytest.mark.parametrize(
    "path",
    ["app/logic.py", "tests/test_logic.py", "tests/conftest.py", "tests/support.py"],
)
def test_without_extras_the_import_sites_match_ruff(tmp_path: Path, path: str) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            path: """\
                import top
                if enabled:
                    import plugin
                try:
                    import optional
                except ImportError:
                    import fallback
                class Holder:
                    import in_class
                    def load(self):
                        from os import path
                async def start():
                    import first, second
                    if TYPE_CHECKING:
                        import typing
                    try:
                        import nested
                    finally:
                        import x; import y
                    __import__('dynamic')
                """,
        },
    )
    sites = _ruff(root, "--isolated", "--select", "PLC0415", path)

    found = violations(root, ONLY)

    assert len(sites) == 7
    assert [("PLC0415", v.line, v.column) for v in found] == sites
    assert {v.path for v in found} == {path}


def test_project_can_hand_local_imports_to_smelt_and_keep_other_ruff_checks(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        def chart():
            from .chart import draw
            return draw()

        def name():
            import os
            return os.name

        def close(stream):
            try:
                stream.close()
            except Exception:  # noqa: BLE001 -- Best effort at exit.
                return
        """,
    )
    write_project(
        root,
        {
            "pyproject.toml": """\
                [tool.ruff.lint]
                select = ["PL", "RUF", "BLE", "C90"]
                ignore = ["PLC0415", "PLR0911", "PLR0912", "PLR0915"]
                """,
            "smelt.yml": CONFIG + f"rules: {{{RULE}: on}}\n",
        },
    )
    assert _ruff(root, "app/cli.py") == []
    [problem] = violations(root)
    assert (problem.code, problem.line) == (RULE, 6)

    source = root / "app/cli.py"
    source.write_text(
        source.read_text(encoding="utf-8").replace(
            "import os", "import os  # noqa: PLC0415 -- Keep startup fast."
        ),
        encoding="utf-8",
    )
    [(code, line, _)] = _ruff(root, "app/cli.py")
    assert (code, line) == ("RUF100", 6)


def _ruff(root: Path, *args: str) -> list[tuple[str, int, int]]:
    executable = shutil.which("ruff")
    assert executable is not None
    result = subprocess.run(
        [executable, "check", "--no-cache", "--output-format=json", *args],
        cwd=root,
        check=False,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode in (0, 1), result.stderr
    return [
        (v["code"], v["location"]["row"], v["location"]["column"])
        for v in json.loads(result.stdout)
    ]
