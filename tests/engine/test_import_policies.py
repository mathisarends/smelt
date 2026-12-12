from pathlib import Path

from smelt.engine.briefing import build_briefing, resolve_target
from tests.helpers import check, write_project


def test_context_for_a_planned_consumer_includes_only_its_symbol_contract(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 2
            project: {root_packages: [app]}
            architecture:
              optional_imports: {audio: {entries: [app], imports: [sdk]}}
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
