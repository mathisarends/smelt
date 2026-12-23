from pathlib import Path

import pytest

from smelt.config.errors import ConfigError
from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.targets import resolve_target
from tests.helpers import check, violations, write_project

_CONFIG = """
version: 3
project: {root_packages: [app]}
architecture:
  optional_imports:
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
            + "  importers: {sounddevice: {only: [app.cli, app.plugin]}}\n",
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
version: 3
project: {root_packages: [app]}
architecture:
  optional_import_entries: [app, app.cli]
  optional_imports:
    audio: {imports: [sounddevice]}
    video: {entries: [app.plugin, app], imports: [cv2]}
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
            "smelt.yml": _SHARED.replace(
                "  optional_import_entries: [app, app.cli]\n", ""
            ),
            "app/__init__.py": "",
        },
    )

    with pytest.raises(
        ConfigError,
        match=r"optional_imports\.audio needs entries or optional_import_entries",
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
