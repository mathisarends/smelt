from pathlib import Path

import pytest

from smelt.config import ConfigError
from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.targets import resolve_target
from tests.helpers import check, violations, write_project

_CONFIG = """
version: 5
project: {root_packages: [app]}
architecture:
  optional_imports:
    extras:
      audio: {entries: [app, app.cli], imports: [sounddevice]}
"""


def _project(root: Path, adapter: str) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "from .audio import play\n",
            "app/audio.py": adapter,
            "app/cli.py": "import sys\n",
            "app/plugin.py": "import sounddevice\n",
        },
    )


def test_eager_facade_reports_one_shortest_path_despite_cycle(tmp_path: Path) -> None:
    root = _project(
        tmp_path, "import app\nimport app.plugin\nimport sounddevice as sdk\n"
    )
    result = check(root)
    [found] = result.report.violations
    assert (found.code, found.line, found.path, found.target_module) == (
        "architecture/eager-optional-import",
        1,
        "app/__init__.py",
        "sounddevice",
    )
    assert [(edge.imported, edge.line) for edge in found.import_chain] == [
        ("app.audio", 1),
        ("sounddevice", 3),
    ]
    assert found.expected is not None
    assert found.expected["extra"] == "audio"
    assert found.hint is not None
    assert "PLC0415" in found.hint
    target = resolve_target(result.context, "app/cli.py")
    brief = build_briefing(result.context, target, result.report)
    assert brief.to_json()["optional_imports"]["audio"]["entries"] == ["app", "app.cli"]
    assert "without extra audio (sounddevice)" in render_briefing(brief, result.context)


@pytest.mark.parametrize(
    "adapter",
    [
        "def play():\n    import sounddevice\n",
        "if TYPE_CHECKING:\n    import sounddevice\n",
        "try:\n    import sounddevice\nexcept ImportError:\n    pass\n",
        "if enabled:\n    import sounddevice\n",
        "def __getattr__(name):\n    return __import__('sounddevice')\n",
        "sdk = __import__(name)\n",
        "run = lambda: __import__('sounddevice')\n",
    ],
)
def test_deferred_and_uncertain_imports_are_not_eager(
    tmp_path: Path, adapter: str
) -> None:
    assert violations(_project(tmp_path, adapter)) == []


def test_direct_loader_and_separate_direct_import_policy(tmp_path: Path) -> None:
    root = _project(tmp_path, "def play():\n    import sounddevice\n")
    write_project(
        root,
        {
            "smelt.yml": _CONFIG
            + "  third_party: {app.cli: [sounddevice], app.plugin: [sounddevice]}\n",
            "app/cli.py": "from importlib import import_module as load\nsdk = load('sounddevice')\n",
        },
    )
    adapter, cli = violations(root)
    assert (adapter.code, adapter.source_module) == (
        "architecture/forbidden-importer",
        "app.audio",
    )
    assert (cli.code, cli.line, cli.source_module) == (
        "architecture/eager-optional-import",
        2,
        "app.cli",
    )
    assert cli.expected is not None
    assert cli.expected["dependency"] == "sounddevice"


_SHARED = """
version: 5
project: {root_packages: [app]}
architecture:
  optional_imports:
    default_entries: [app, app.cli]
    extras:
      audio: {imports: [sounddevice]}
      video: {add_entries: [app.plugin, app], imports: [cv2]}
"""


def test_shared_entries_apply_to_every_extra(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _SHARED,
            "app/__init__.py": "",
            "app/cli.py": "import sounddevice\n",
            "app/plugin.py": "import cv2\n",
            "app/other.py": "import cv2\nimport sounddevice\n",
        },
    )

    result = check(root)

    assert sorted(
        (v.expected["entry"], v.expected["extra"])
        for v in result.report.violations
        if v.expected is not None
    ) == [("app.cli", "audio"), ("app.plugin", "video")]
    target = resolve_target(result.context, "app/other.py")
    brief = build_briefing(result.context, target, result.report)
    extras = brief.to_json()["optional_imports"]
    assert extras["audio"]["entries"] == ["app", "app.cli"]
    assert extras["video"]["entries"] == ["app", "app.cli", "app.plugin"]


def test_an_extra_without_any_entry_is_rejected(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _SHARED.replace("    default_entries: [app, app.cli]\n", ""),
            "app/__init__.py": "",
        },
    )

    with pytest.raises(
        ConfigError,
        match=r"optional_imports\.extras\.audio.*at least one entry",
    ):
        check(tmp_path)


def test_a_missing_shared_entry_is_a_configuration_error(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _SHARED.replace("[app, app.cli]", "[app, app.clii]"),
            "app/__init__.py": "",
            "app/cli.py": "",
            "app/plugin.py": "",
        },
    )

    with pytest.raises(ConfigError, match=r'module "app.clii" does not exist'):
        check(tmp_path)


_LAZY = """
version: 5
project: {root_packages: [app]}
architecture:
  optional_imports:
    default_entries: [app.cli]
    extras:
      plot: {imports: [matplotlib]}
"""
_DRAW_BRANCH = """\
__all__ = ["draw", "always"]
def __getattr__(name):
    if name == "draw":
        from .chart import draw
        return draw
    raise AttributeError(name)
"""


def _lazy_project(root: Path, *, cli: str, api: str = _DRAW_BRANCH) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": _LAZY,
            "app/__init__.py": "",
            "app/api.py": api,
            "app/chart.py": "from matplotlib import pyplot\n",
            "app/cli.py": cli,
            "app/ordinary.py": "def fallback(name): return 7\n",
        },
    )


@pytest.mark.parametrize(
    "api",
    [
        _DRAW_BRANCH,
        "from .ordinary import fallback as __getattr__\n" + _DRAW_BRANCH,
        _DRAW_BRANCH + "__getattr__: object\n",
        _DRAW_BRANCH + "def unrelated():\n    draw = None\n",
        _DRAW_BRANCH.replace("import draw", "import draw as plot").replace(
            "return draw", "return plot"
        ),
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from .chart import draw\n" + _DRAW_BRANCH,
        """\
        __all__ = ["draw", "always"]
        def __getattr__(name):
            if name == "always":
                from .ordinary import always
                return always
            if name == "draw":
                from .chart import draw
                return draw
            raise AttributeError(name)
        """,
        """\
        __all__ = ["draw"]
        def __getattr__(name):
            match name:
                case "draw":
                    from .chart import draw
                    return draw
            raise AttributeError(name)
        """,
    ],
    ids=[
        "if",
        "earlier-handler",
        "annotation-only",
        "local-binding",
        "alias",
        "type-checking-import",
        "second-branch",
        "match",
    ],
)
def test_named_import_runs_the_lazy_export_at_startup(tmp_path: Path, api: str) -> None:
    root = _lazy_project(
        tmp_path, cli="import app.api\nfrom app.api import draw\n", api=api
    )

    [finding] = violations(root)

    assert (finding.code, finding.path, finding.line, finding.target_module) == (
        "architecture/eager-optional-import",
        "app/cli.py",
        2,
        "matplotlib",
    )
    assert [link.imported for link in finding.import_chain] == [
        "app.api",
        "app.chart",
        "matplotlib",
    ]


@pytest.mark.parametrize(
    "cli",
    [
        "import app.api\n",
        "from app import api\n",
        "from app.api import always\n",
        "def main():\n    from app.api import draw\n",
        "if TYPE_CHECKING:\n    from app.api import draw\n",
    ],
    ids=["package", "module", "other-name", "deferred", "type-checking"],
)
def test_other_imports_do_not_run_the_lazy_export(tmp_path: Path, cli: str) -> None:
    assert violations(_lazy_project(tmp_path, cli=cli)) == []


@pytest.mark.parametrize(
    "api",
    [
        _DRAW_BRANCH.replace('["draw", "always"]', '["always"]'),
        _DRAW_BRANCH.replace('__all__ = ["draw", "always"]\n', ""),
        _DRAW_BRANCH.replace('["draw", "always"]', "sorted(EXPORTS)"),
        "from .ordinary import draw\n" + _DRAW_BRANCH,
        "from .ordinary import *\n" + _DRAW_BRANCH,
        "def draw(): ...\n" + _DRAW_BRANCH,
        "try:\n    from .ordinary import draw\nexcept ImportError:\n    pass\n"
        + _DRAW_BRANCH,
        "with guard():\n    from .ordinary import draw\n" + _DRAW_BRANCH,
        _DRAW_BRANCH + "__getattr__ = wrap(__getattr__)\n",
        _DRAW_BRANCH + "from .ordinary import fallback as __getattr__\n",
        _DRAW_BRANCH + "__getattr__: object = lambda name: 7\n",
        _DRAW_BRANCH + "__getattr__, other = handlers\n",
        _DRAW_BRANCH + "del __getattr__\n",
        _DRAW_BRANCH.replace("return draw", "return other"),
        _DRAW_BRANCH.replace("return draw", "return draw()"),
        _DRAW_BRANCH.replace('name == "draw"', 'name == "draw" and enabled'),
        _DRAW_BRANCH.replace('name == "draw"', "name in EXPORTS"),
        _DRAW_BRANCH.replace('name == "draw"', 'other == "draw"'),
        """\
        __all__ = ["draw"]
        def __getattr__(name):
            match name:
                case "draw" if enabled:
                    from .chart import draw
                    return draw
            raise AttributeError(name)
        """,
    ],
    ids=[
        "not-public",
        "without-all",
        "dynamic-all",
        "bound-import",
        "star-import",
        "bound-function",
        "fallback-import",
        "import-in-block",
        "replaced-handler",
        "imported-handler",
        "annotated-handler",
        "unpacked-handler",
        "deleted-handler",
        "different-value",
        "called-value",
        "compound-condition",
        "lookup",
        "other-variable",
        "guarded-case",
    ],
)
def test_shadowed_and_dynamic_lazy_exports_are_not_reported(
    tmp_path: Path, api: str
) -> None:
    root = _lazy_project(tmp_path, cli="from app.api import draw\n", api=api)

    assert violations(root) == []


def test_lazy_export_sharing_its_name_with_a_submodule_is_uncertain(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _LAZY,
            "app/__init__.py": "",
            "app/api/__init__.py": _DRAW_BRANCH.replace(".chart", "..chart"),
            "app/api/draw.py": "",
            "app/chart.py": "import matplotlib\n",
            "app/cli.py": "from app.api import draw\n",
        },
    )

    assert violations(root) == []


def test_lazy_exports_forward_through_each_other_despite_a_cycle(
    tmp_path: Path,
) -> None:
    root = _lazy_project(tmp_path, cli="from app.outer import draw, loop\n")
    write_project(
        root,
        {
            "app/outer.py": """\
                __all__ = ["draw", "loop"]
                def __getattr__(name):
                    if name == "draw":
                        from .api import draw
                        return draw
                    if name == "loop":
                        from .outer import loop
                        return loop
                    raise AttributeError(name)
            """
        },
    )

    [finding] = violations(root)

    assert [link.imported for link in finding.import_chain] == [
        "app.outer",
        "app.api",
        "app.chart",
        "matplotlib",
    ]


def test_each_name_of_a_package_loads_its_own_extra(tmp_path: Path) -> None:
    root = _lazy_project(tmp_path, cli="from app.api import draw, trace\n")
    write_project(
        root,
        {
            "smelt.yml": _LAZY + "      tracing: {imports: [opentelemetry.sdk]}\n",
            "app/api.py": """\
                __all__ = ["draw", "trace"]
                def __getattr__(name):
                    if name == "draw":
                        from .chart import draw
                        return draw
                    if name == "trace":
                        from .tracing import trace
                        return trace
                    raise AttributeError(name)
            """,
            "app/tracing.py": "from opentelemetry.sdk.trace import TracerProvider\n",
        },
    )

    found = violations(root)

    assert sorted(v.expected["extra"] for v in found if v.expected is not None) == [
        "plot",
        "tracing",
    ]
