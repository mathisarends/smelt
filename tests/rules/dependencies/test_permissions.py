from pathlib import Path

from smelt.config import load_config
from smelt.engine.briefing import build_briefing, render_briefing, resolve_target
from tests.helpers import check, violations, write_project


def test_only_direct_importers_need_permission(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "extends: base.yml\n",
            "base.yml": """
            version: 2
            project: {root_packages: [app]}
            architecture:
              import_graph: {transitive: true, type_checking: ignore}
              importers:
                yaml:
                  only: [app.skills.files, app.adapters.**]
                  reason: Keep parsing in the adapter.
        """,
            "app/__init__.py": "",
            "app/skills/__init__.py": "",
            "app/skills/files/__init__.py": "import yaml\nfrom yaml import safe_load\n",
            "app/skills/files/child.py": "import yaml.events as events\n",
            "app/adapters/__init__.py": "import yaml\n",
            "app/adapters/reader.py": "import yaml\n",
            "app/skills/other.py": "def read():\n    from yaml import safe_load as parse\n",
            "app/store.py": "from app.skills.files import read\nimport yaml_tools\nif TYPE_CHECKING:\n    import yaml\n",
            "app/load.py": "__import__('yaml')\n",
        },
    )
    result = check(root)
    found = result.report.violations
    assert [(v.code, v.source_module, v.line) for v in found] == [
        ("ARC015", "app.load", 1),
        ("ARC015", "app.skills.files.child", 1),
        ("ARC015", "app.skills.other", 2),
    ]
    assert found[-1].expected == {
        "dependency": "yaml",
        "only": ["app.skills.files", "app.adapters.**"],
        "key": "architecture.importers.yaml",
        "source": "base.yml",
        "reason": "Keep parsing in the adapter.",
    }
    target = resolve_target(result.context, "app/store.py")
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    )
    assert brief.to_json()["importers"]["yaml"]["source"] == "base.yml"
    assert "Keep parsing in the adapter." in render_briefing(brief, result.context)


def test_relative_import_and_independent_layer_policy(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 2
            project: {root_packages: [app]}
            architecture:
              layers:
                domain: {path: domain}
                infra: {path: infra}
              importers:
                app.infra: {only: [app.domain.adapter]}
        """,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/infra/__init__.py": "",
            "app/infra/db.py": "",
            "app/domain/adapter.py": "from ..infra import db\n",
            "app/domain/other.py": "if TYPE_CHECKING:\n    from ..infra import db\n",
        },
    )
    assert [(v.code, v.source_module) for v in violations(root)] == [
        ("ARC001", "app.domain.adapter"),
        ("ARC001", "app.domain.other"),
        ("ARC015", "app.domain.other"),
    ]


def test_importer_policy_can_be_disabled(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject: {root_packages: [app]}\narchitecture: {importers: {yaml: {only: []}}}\nrules: {ARC015: off}\n",
            "app/__init__.py": "import yaml\n",
        },
    )
    assert violations(root) == []
