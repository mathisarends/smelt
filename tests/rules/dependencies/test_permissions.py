from pathlib import Path

import pytest

from smelt.config import ConfigError, load_config
from smelt.diagnostics.report import ConfigurationDiagnostic
from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions
from smelt.engine.targets import resolve_target
from tests.helpers import check, violations, write_project


def test_a_star_stands_for_one_segment_of_a_module_and_its_subtree(
    tmp_path: Path,
) -> None:
    use = "from fastapi_canon import Feature as Section"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                architecture:
                  third_party:
                    app.features.*.feature: [fastapi_canon.Feature]
                    app.features.*.jobs: [fastapi_canon.Feature]
            """,
            "app/__init__.py": "",
            "app/features/alerts/feature.py": use,
            "app/features/orders/feature.py": f"def build():\n    {use}",
            "app/features/orders/jobs/__init__.py": use,
            "app/features/orders/jobs/send.py": use,
            "app/features/orders/jobs_extra.py": use,
            "app/features/feature.py": use,
            "app/features/alerts/feature_extra.py": use,
            "app/features/archive/feature/other.py": use,
            "app/features/extra/nested/feature.py": use,
            "app/features/orders/router.py": "from fastapi_canon import Router",
            "app/features/orders/module.py": "import fastapi_canon as canon\ncanon.Feature()",
        },
    )
    result = check(root)
    found = result.report.violations
    assert [(v.code, v.source_module) for v in found] == [
        ("architecture/forbidden-importer", "app.features.alerts.feature_extra"),
        ("architecture/forbidden-importer", "app.features.extra.nested.feature"),
        ("architecture/forbidden-importer", "app.features.feature"),
        ("architecture/forbidden-importer", "app.features.orders.jobs_extra"),
    ]
    assert found[0].expected is not None
    assert found[0].expected["modules"] == [
        "app.features.*.feature",
        "app.features.*.jobs",
    ]
    target = resolve_target(result.context, "app/features/orders/feature.py")
    brief = build_briefing(result.context, target, result.report)
    assert "app.features.*.feature" in render_briefing(brief, result.context)


def test_only_modules_that_import_a_reserved_library_themselves_need_an_entry(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "extends: base.yml\n",
            "base.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              import_graph: {transitive: true, type_checking: ignore}
              third_party:
                app.skills.files: [yaml]
                app.adapters: [yaml]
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
        ("architecture/forbidden-importer", "app.skills.other", 2),
    ]
    assert found[-1].message == (
        "app.skills.other must not import yaml (only app.skills.files, app.adapters may)"
    )
    assert found[-1].expected == {
        "library": "yaml",
        "modules": ["app.skills.files", "app.adapters"],
        "layers": [],
        "key": "architecture.third_party.app.skills.files",
        "source": "base.yml",
    }
    target = resolve_target(result.context, "app/adapters/reader.py")
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    )
    assert brief.to_json()["reserved_libraries"] == {
        "app.skills.files": {"libraries": ["yaml"], "source": "base.yml"},
        "app.adapters": {"libraries": ["yaml"], "source": "base.yml"},
    }
    rendered = render_briefing(brief, result.context)
    assert "Libraries reserved for app.adapters (base.yml): yaml" in rendered
    assert "1 library owner declared elsewhere" in rendered


def test_a_reserved_library_can_be_left_unchecked(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture: {third_party: {app.files: [yaml]}}\nrules: {architecture/forbidden-importer: off}\n",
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
            version: 5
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


_NO_MATCH = "matches no analyzed import, installed module or declared dependency"


def _project(tmp_path: Path, architecture: str, **files: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": f"""
            version: 5
            project: {{root_packages: [app], source_roots: ["."]}}
            architecture:
            {architecture}
            """,
            "app/__init__.py": "",
            "app/m.py": "import yaml\n",
            "app/other.py": "",
            **files,
        },
    )


def test_a_misspelled_library_is_reported_with_a_suggestion(tmp_path: Path) -> None:
    root = _project(tmp_path, "  third_party: {app.other: [yamll]}")

    report = check(root).report

    assert report.violations == ()
    assert report.configuration_diagnostics == (
        ConfigurationDiagnostic(
            "smelt.yml",
            "architecture.third_party.app.other",
            f"yamll {_NO_MATCH}; did you mean yaml?",
        ),
    )


def test_an_import_beyond_the_top_level_package_is_no_suggestion(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "  third_party: {app.other: [yamll]}",
        **{"app/m.py": "from ..yaml import load\n"},
    )

    report = check(root).report

    assert [d.message for d in report.configuration_diagnostics] == [
        f"yamll {_NO_MATCH}"
    ]


def test_an_optional_import_that_matches_nothing_is_reported(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "  optional_imports: {extras: {y: {entries: [app.m], imports: [yaml, yamll]}}}",
    )

    report = check(root).report

    assert [(d.key, d.message) for d in report.configuration_diagnostics] == [
        (
            "architecture.optional_imports.y.imports[1]",
            f"yamll {_NO_MATCH}; did you mean yaml?",
        )
    ]


def test_known_dependencies_nobody_imports_yet_stay_silent(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "  third_party: {app.other: [pytest, some_lib, fancy]}",
        **{
            "pyproject.toml": """
            [project]
            name = "app"
            version = "0"
            dependencies = ["some-lib>=1"]
            [dependency-groups]
            extra = ["PyFancy; python_version > '3'"]
            """,
        },
    )

    assert check(root).report.configuration_diagnostics == ()


def test_limited_checks_do_not_judge_policy_names(tmp_path: Path) -> None:
    root = _project(tmp_path, "  third_party: {app.other: [yamll]}")

    report = check(root, CheckOptions(paths=("app/m.py",))).report

    assert report.configuration_diagnostics == ()


_RESERVED = CheckOptions(select=("architecture/forbidden-importer",))


def test_the_most_specific_entry_decides_who_may_import_a_library(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "  third_party:\n"
        "                app.db: [sqlalchemy]\n"
        "                app.tables: [sqlalchemy.orm]",
        **{
            "app/m.py": "",
            "app/db.py": "import sqlalchemy\nfrom sqlalchemy.orm import Session\n",
            "app/tables.py": "from sqlalchemy.orm import Mapped\nimport sqlalchemy\n",
        },
    )

    found = violations(root, _RESERVED)

    assert [(v.source_module, v.line, v.message) for v in found] == [
        (
            "app.db",
            2,
            "app.db must not import sqlalchemy.orm (only app.tables may)",
        ),
        (
            "app.tables",
            2,
            "app.tables must not import sqlalchemy (only app.db may)",
        ),
    ]


def test_a_layer_may_share_a_library_with_a_module(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "  layers: {adapters: [], domain: []}\n"
        "              layer_modules: {adapters: [app.adapters], domain: [app.domain]}\n"
        "              third_party: {adapters: [yaml], app.m: [yaml]}",
        **{
            "app/adapters.py": "import yaml\n",
            "app/domain.py": "import yaml\n",
            "app/other.py": "import yaml\n",
        },
    )

    found = violations(root)

    assert [(v.code, v.source_module) for v in found] == [
        ("architecture/forbidden-importer", "app.domain"),
        ("architecture/forbidden-importer", "app.other"),
    ]
    assert found[0].message == (
        "app.domain must not import yaml (only app.m, layer adapters may)"
    )


_OWNED = """
version: 5
project: {root_packages: [app]}
architecture:
  import_graph: {transitive: true}
  layers:
    cli: [skills, core]
    skills: [core]
    core: []
  layer_modules:
    cli: [app.cli]
    skills: [app.skills]
    core: [app.core]
  third_party:
    app.*.files: [yaml]
"""


def _owned(tmp_path: Path, files: dict[str, str]) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": _OWNED,
            "app/__init__.py": "",
            "app/cli.py": "import app.skills.loader\n",
            "app/skills/__init__.py": "",
            "app/skills/files.py": "import yaml\n",
            "app/skills/loader.py": "import app.skills.files\n",
            "app/core.py": "",
            **files,
        },
    )


_LAYERS = CheckOptions(
    select=(
        "architecture/forbidden-layer-dependency",
        "architecture/forbidden-importer",
    )
)


def test_layers_reach_a_reserved_library_through_its_module(tmp_path: Path) -> None:
    root = _owned(tmp_path, {})

    assert violations(root, _LAYERS) == []


def test_layers_reach_a_library_through_a_layer_that_lists_it(tmp_path: Path) -> None:
    root = _owned(tmp_path, {"app/skills/other.py": "import json5\n"})
    write_project(
        root,
        {
            "smelt.yml": _OWNED + "    skills: [json5]\n",
            "app/cli.py": "import app.skills.other\n",
        },
    )

    assert violations(root, _LAYERS) == []


def test_a_path_around_the_reserved_module_is_reported_where_it_starts(
    tmp_path: Path,
) -> None:
    root = _owned(
        tmp_path,
        {
            "app/cli.py": "import app.skills.loader\nimport app.core\n",
            "app/core.py": "import app.skills.other\n",
            "app/skills/other.py": "import yaml\n",
        },
    )

    found = violations(root, _LAYERS)

    assert sorted((v.code, v.source_module) for v in found) == [
        ("architecture/forbidden-importer", "app.skills.other"),
        ("architecture/forbidden-layer-dependency", "app.core"),
    ]
    assert found[0].target_module == "app.skills.other"


def test_context_shows_reserved_libraries_to_the_modules_that_own_them(
    tmp_path: Path,
) -> None:
    root = _owned(tmp_path, {})
    result = check(root)

    def rendered(path: str) -> str:
        target = resolve_target(result.context, path)
        brief = build_briefing(
            result.context,
            target,
            result.report,
            loaded=load_config(root / "smelt.yml"),
        )
        return render_briefing(brief, result.context)

    assert "Libraries reserved for app.*.files (smelt.yml): yaml" in rendered(
        "app/skills/files.py"
    )
    assert "Libraries reserved" not in rendered("app/cli.py")


def test_an_import_beyond_the_top_level_package_is_no_dependency(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              third_party: {app.adapter: [yaml]}
            """,
            "app/__init__.py": "",
            "app/broken.py": "from .. import yaml\n",
            "app/direct.py": "import yaml\n",
        },
    )

    assert [(v.code, v.path) for v in violations(root)] == [
        ("architecture/forbidden-importer", "app/direct.py")
    ]


def test_consumer_entry_points_check_resolved_modules(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "extends: api.yml",
            "api.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              packages:
                accounts:
                  match: app.features.accounts
                  public: [".", application, contracts]
                  public_by_consumer:
                    app.features.reminders.**: ["."]
                    app.features.orders: [contracts]
            """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            "app/features/accounts/__init__.py": "from .application import Recipients",
            "app/features/accounts/application/__init__.py": "class Recipients: ...",
            "app/features/accounts/contracts.py": "from .application import Recipients",
            "app/features/accounts/private.py": "",
            "app/features/legacy.py": "import app.features.accounts.application",
            "app/features/reminders/application/send.py": """
            from app.features.accounts import Recipients
            from app.features.accounts.application import DeleteAccount
            import app.features.accounts.application as accounts_app
            from app.features.accounts import application as accounts_app
            from ...accounts import application as relative
            from ...accounts import Recipients as alias
            """,
            "app/features/orders.py": """
            from .accounts.contracts import Recipients
            from .accounts import Recipients
            """,
            "app/features/other.py": "import app.features.accounts.private",
        },
    )
    result = check(root, CheckOptions(select=("api/forbidden-module-import",)))
    found = result.report.violations
    assert [(v.source_module, v.line) for v in found] == [
        ("app.features.orders", 2),
        ("app.features.other", 1),
        ("app.features.reminders.application.send", 2),
        ("app.features.reminders.application.send", 3),
        ("app.features.reminders.application.send", 4),
        ("app.features.reminders.application.send", 5),
    ]
    last = found[-1]
    assert last.target_module == "app.features.accounts.application"
    assert last.expected
    assert last.expected["public"] == ["app.features.accounts"]
    assert last.expected["source"] == "api.yml"
    assert (
        last.expected["key"]
        == "architecture.packages.accounts.public_by_consumer.app.features.reminders.**"
    )
    target = resolve_target(
        result.context, "app/features/reminders/application/send.py"
    )
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    )
    assert "public_by_consumer" in render_briefing(brief, result.context)


@pytest.mark.parametrize("selector", ["app", "app.**"])
def test_a_consumer_name_covers_the_package_and_its_submodules(
    tmp_path: Path, selector: str
) -> None:
    use = "import app.plugins.spot.hooks"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
            version: 6
            project: {{root_packages: [app, appx]}}
            architecture:
              packages:
                - match: app.plugins.*
                  public: [".", hooks]
                  public_by_consumer: {{"{selector}": ["."]}}
            """,
            "app/__init__.py": "",
            "app/main.py": use,
            "app/core/__init__.py": "",
            "app/core/jobs.py": use,
            "app/plugins/__init__.py": "",
            "app/plugins/spot/__init__.py": "",
            "app/plugins/spot/hooks.py": "",
            "app/plugins/spot/setup.py": use,
            "appx/__init__.py": use,
        },
    )

    result = check(root, CheckOptions(select=("api/forbidden-module-import",)))

    found = result.report.violations
    assert [v.source_module for v in found] == ["app.core.jobs", "app.main"]
    assert found[0].expected
    assert found[0].expected["selector"] == selector
    target = resolve_target(result.context, "app/core/jobs.py")
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    )
    [policy] = brief.to_json()["public_by_consumer"]
    assert policy["allowed"] == ["app.plugins.spot"]
    outside = resolve_target(result.context, "appx/__init__.py")
    assert (
        build_briefing(result.context, outside, result.report).to_json()[
            "public_by_consumer"
        ]
        == []
    )


@pytest.mark.parametrize("selector", ["app.orders", "app.orders.**"])
def test_a_symbol_consumer_name_covers_the_package_and_its_submodules(
    tmp_path: Path, selector: str
) -> None:
    use = "from app.auth.api import Settings"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
            version: 6
            project: {{root_packages: [app]}}
            architecture:
              packages:
                - match: app.auth
                  public: [api]
                  symbols: {{api: {{"{selector}": [current_user]}}}}
            """,
            "app/__init__.py": "",
            "app/auth/__init__.py": "",
            "app/auth/api.py": "class Settings: pass\ndef current_user(): pass\n",
            "app/orders/__init__.py": use,
            "app/orders/router.py": use,
            "app/orders/checkout/pay.py": "from app.auth.api import current_user",
            "app/orders_export.py": use,
        },
    )

    result = check(root, CheckOptions(select=("api/forbidden-symbol-import",)))

    found = result.report.violations
    assert [v.source_module for v in found] == ["app.orders", "app.orders.router"]
    target = resolve_target(result.context, "app/orders/router.py")
    [policy] = build_briefing(result.context, target, result.report).to_json()[
        "symbol_access"
    ]
    assert policy["allowed"] == ["current_user"]
    outside = resolve_target(result.context, "app/orders_export.py")
    assert (
        build_briefing(result.context, outside, result.report).to_json()[
            "symbol_access"
        ]
        == []
    )


def test_a_symbol_contract_leaves_imports_inside_its_package_alone(
    tmp_path: Path,
) -> None:
    use = "from app.auth.api import Settings"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 6
            project: {root_packages: [app]}
            architecture:
              packages:
                - match: app.auth
                  public: [api]
                  symbols: {api: {app: [current_user]}}
            """,
            "app/__init__.py": "",
            "app/auth/__init__.py": "",
            "app/auth/api.py": "class Settings: pass\ndef current_user(): pass\n",
            "app/auth/setup.py": use,
            "app/main.py": use,
        },
    )

    found = violations(root)

    assert [v.source_module for v in found] == ["app.main"]


def test_feature_root_is_a_cross_feature_target(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              features: {root: app.features}
              layers:
                contracts: []
                application: [contracts]
              feature_paths:
                contracts: .
                application: application
              cross_feature:
                allow:
                  reminders.application: [accounts.contracts]
            """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            "app/features/accounts/__init__.py": "class Recipients: ...",
            "app/features/reminders/application/send.py": "from ...accounts import Recipients",
            "app/features/orders/application/send.py": "from ...accounts import Recipients",
        },
    )
    result = check(root, CheckOptions(select=("architecture/cross-feature-import",)))
    [found] = result.report.violations
    assert found.source_module == "app.features.orders.application.send"
    assert found.edge == "orders.application -> accounts.contracts"
    target = resolve_target(result.context, "app/features/accounts/__init__.py")
    brief = build_briefing(
        result.context, target, result.report, loaded=load_config(root / "smelt.yml")
    ).to_json()
    assert brief["layer"] == "contracts"
    assert brief["layer_assignment"] == {
        "key": "architecture.feature_paths.contracts",
        "prefix": "app.features.accounts",
        "source": "smelt.yml",
        "inherited": False,
    }


@pytest.mark.parametrize(
    ("policy", "reason"),
    [
        pytest.param(
            "public_by_consumer: {app.main: []}", "requires public", id="no-public"
        ),
        pytest.param(
            "public: ['.'], public_by_consumer: {app.main: [private]}",
            "requires exact entries in public",
            id="cannot-expose-private",
        ),
        pytest.param(
            "public: ['.'], public_by_consumer: {app.*: ['.']}",
            'consumer "app\\.\\*" is not a dotted module name; name a module such '
            "as app\\.orders, which also covers its submodules",
            id="invalid-consumer",
        ),
        pytest.param(
            "public: ['.'], symbols: {'.': {app.*: [load]}}",
            'consumer "app\\.\\*" is not a dotted module name',
            id="invalid-symbol-consumer",
        ),
    ],
)
def test_invalid_consumer_entry_points(
    tmp_path: Path, policy: str, reason: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
            version: 5
            project: {{root_packages: [app]}}
            architecture:
              packages:
                accounts: {{match: app.accounts, {policy}}}
            """,
            "app/__init__.py": "",
            "app/accounts/__init__.py": "",
        },
    )
    with pytest.raises(ConfigError, match=reason):
        check(root)
