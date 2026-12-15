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
            version: 3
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
        ("architecture/forbidden-importer", "app.load", 1),
        ("architecture/forbidden-importer", "app.skills.files.child", 1),
        ("architecture/forbidden-importer", "app.skills.other", 2),
    ]
    assert found[-1].expected == {
        "dependency": "yaml",
        "only": ["app.skills.files", "app.adapters.**"],
        "key": "architecture.importers.yaml",
        "source": "base.yml",
        "reason": "Keep parsing in the adapter.",
    }
    # An allowed importer sees the policy with its reason and declaring file.
    target = resolve_target(result.context, "app/adapters/reader.py")
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    )
    assert brief.to_json()["importers"]["yaml"]["source"] == "base.yml"
    rendered = render_briefing(brief, result.context)
    assert "Direct importers of yaml (base.yml): app.skills.files, app.adapters.**" in (
        rendered
    )
    assert "Keep parsing in the adapter." in rendered


def test_relative_import_and_independent_layer_policy(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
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
        ("architecture/forbidden-layer-dependency", "app.domain.adapter"),
        ("architecture/forbidden-importer", "app.domain.other"),
        ("architecture/forbidden-layer-dependency", "app.domain.other"),
    ]


def test_importer_policy_can_be_disabled(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\narchitecture: {importers: {yaml: {only: []}}}\nrules: {architecture/forbidden-importer: off}\n",
            "app/__init__.py": "import yaml\n",
        },
    )
    assert violations(root) == []


def test_named_exports_are_checked_before_local_aliases(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "extends: api.yml\n",
            "api.yml": """
            version: 3
            project: {root_packages: [app]}
            architecture:
              packages:
                auth:
                  match: app.auth
                  public: [api, api.tools]
                  symbols:
                    api:
                      app.orders.**: [current_user]
              canonical_exports: {app.auth.impl.Settings: app.auth.api.CookieSettings}
              importers: {app.auth.api: {only: [app.orders.**, app.main]}}
        """,
            "app/__init__.py": "",
            "app/auth/__init__.py": "",
            "app/auth/impl.py": "class Settings: pass\ndef current_user(): pass\n",
            "app/auth/api/__init__.py": "from ..impl import Settings as CookieSettings, current_user\n__all__ = ['CookieSettings','current_user']\n",
            "app/auth/api/tools.py": "",
            "app/main.py": "from app.auth.api import CookieSettings\n",
            "app/orders/__init__.py": "",
            "app/orders/router.py": """
            from app.auth.api import current_user as principal
            from ..auth.api import CookieSettings as Options
            from app.auth.api import tools, unknown
            from app.auth.api import *
            import app.auth.api as api
            obj = api.CookieSettings
            from app.auth.impl import current_user
        """,
        },
    )
    result = check(root)
    assert [(v.code, v.line) for v in result.report.violations] == [
        ("api/forbidden-symbol-import", 2),
        ("api/forbidden-module-import", 7),
    ]
    symbol = result.report.violations[0]
    assert symbol.expected == {
        "entry": "app.auth.api",
        "consumer": "app.orders.router",
        "selector": "app.orders.**",
        "allowed": ["current_user"],
        "symbol": "CookieSettings",
        "definition": "app.auth.impl.Settings",
        "canonical_export": "app.auth.api.CookieSettings",
        "key": "architecture.packages.auth.symbols.api.app.orders.**",
        "source": "api.yml",
    }
    target = resolve_target(result.context, "app/orders/router.py")
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    )
    [policy] = brief.to_json()["symbol_access"]
    assert policy["allowed"] == ["current_user"]
    assert "api.yml" in render_briefing(brief, result.context)


def test_allowed_export_does_not_grant_module_access(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            architecture:
              packages:
                auth: {match: app.auth, public: ['.'], symbols: {'.': {app.caller: [read]}}}
              importers: {app.auth: {only: []}}
        """,
            "app/__init__.py": "",
            "app/auth/__init__.py": "def read(): pass\n",
            "app/caller.py": "from .auth import read\n",
        },
    )
    assert [v.code for v in violations(root)] == ["architecture/forbidden-importer"]
