from pathlib import Path

import pytest

from smelt.engine.briefing import build_briefing
from smelt.engine.targets import resolve_target
from tests.helpers import check, write_project


def test_context_for_a_planned_consumer_includes_only_its_symbol_contract(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              optional_imports: {extras: {audio: {entries: [app], imports: [sdk]}}}
              importers: {sdk: {only: [app.audio]}}
              packages:
                auth:
                  match: app.auth
                  public: ['.']
                  symbols:
                    '.':
                      app.new: [current_user]
                      app.other: [settings]
        """,
            "app/__init__.py": "",
            "app/auth/__init__.py": "",
        },
    )
    result = check(root)
    target = resolve_target(result.context, "app/new.py")
    brief = build_briefing(result.context, target, result.report)
    data = brief.to_json()
    [contract] = data["symbol_access"]
    assert contract["allowed"] == ["current_user"]
    assert data["optional_imports"]["audio"]["imports"] == ["sdk"]
    data["importers"]["sdk"]["only"].clear()
    assert brief.to_json()["importers"]["sdk"]["only"] == ["app.audio"]


_DEPENDENCY_POLICIES = {
    "smelt.yml": """
    version: 5
    project: {root_packages: [app]}
    architecture:
      optional_imports:
        extras:
          skills: {entries: [app.cli], imports: [yaml]}
          mcp: {entries: [app.server], imports: [fastmcp]}
      importers:
        yaml: {only: [app.files], reason: Keep parsing in one place.}
        fastmcp: {only: [app.mcp.**]}
    """,
    "app/__init__.py": "",
    "app/cli.py": "import app.kernel\n",
    "app/kernel.py": "import os\n",
    "app/plain.py": "",
    "app/files.py": "def read():\n    import yaml\n",
    "app/server.py": "",
    "app/mcp/__init__.py": "",
    "app/mcp/tools.py": "",
}


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "app/plain.py",
            [
                "2 dependency owners and 2 optional extras declared elsewhere "
                "(--format json lists them)"
            ],
        ),
        (
            "app/kernel.py",
            [
                "Loaded at startup by app.cli",
                "  Keep out of eager imports: skills (yaml)",
                "2 dependency owners and 1 optional extra declared elsewhere "
                "(--format json lists them)",
            ],
        ),
        (
            "app/cli.py",
            [
                "Keep app.cli loadable without extra skills (yaml)",
                "2 dependency owners and 1 optional extra declared elsewhere "
                "(--format json lists them)",
            ],
        ),
        (
            "app/files.py",
            [
                "Direct importers of yaml (smelt.yml): app.files",
                "  Keep parsing in one place.",
                "1 dependency owner and 2 optional extras declared elsewhere "
                "(--format json lists them)",
            ],
        ),
        (
            "app/mcp/tools.py",
            [
                "Direct importers of fastmcp (smelt.yml): app.mcp.**",
                "1 dependency owner and 2 optional extras declared elsewhere "
                "(--format json lists them)",
            ],
        ),
    ],
)
def test_context_lists_the_dependency_policies_that_concern_the_module(
    tmp_path: Path, path: str, expected: list[str]
) -> None:
    root = write_project(tmp_path, _DEPENDENCY_POLICIES)
    result = check(root)

    brief = build_briefing(
        result.context, resolve_target(result.context, path), result.report
    )

    assert brief.architecture.import_policies.lines() == expected


def test_context_json_keeps_every_dependency_policy(tmp_path: Path) -> None:
    root = write_project(tmp_path, _DEPENDENCY_POLICIES)
    result = check(root)

    data = build_briefing(
        result.context, resolve_target(result.context, "app/kernel.py"), result.report
    ).to_json()

    assert set(data["optional_imports"]) == {"skills", "mcp"}
    assert set(data["importers"]) == {"yaml", "fastmcp"}
    assert data["loaded_at_startup_by"] == [
        {"entry": "app.cli", "extra": "skills", "imports": ["yaml"]}
    ]
