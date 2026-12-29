from pathlib import Path

import pytest

from smelt.config import ConfigError, load_config
from smelt.diagnostics.report import ConfigurationDiagnostic
from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions
from smelt.engine.targets import resolve_target
from tests.helpers import check, violations, write_project


def test_importer_star_matches_one_segment_before_a_module_or_subtree(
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
                  importers:
                    fastapi_canon.Feature:
                      only: ["app.features.*.feature", "app.features.*.jobs.**"]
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
        ("architecture/forbidden-importer", "app.features.archive.feature.other"),
        ("architecture/forbidden-importer", "app.features.extra.nested.feature"),
        ("architecture/forbidden-importer", "app.features.feature"),
        ("architecture/forbidden-importer", "app.features.orders.jobs_extra"),
    ]
    assert found[0].expected is not None
    assert found[0].expected["only"] == [
        "app.features.*.feature",
        "app.features.*.jobs.**",
    ]
    target = resolve_target(result.context, "app/features/orders/feature.py")
    brief = build_briefing(result.context, target, result.report)
    assert "app.features.*.feature" in render_briefing(brief, result.context)


def test_only_direct_importers_need_permission(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "extends: base.yml\n",
            "base.yml": """
            version: 5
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
            version: 5
            project: {root_packages: [app]}
            architecture:
              layers:
                domain: []
                infra: []
              root_paths:
                domain: domain
                infra: infra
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture: {importers: {yaml: {only: []}}}\nrules: {architecture/forbidden-importer: off}\n",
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
            version: 5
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


def test_a_misspelled_importer_dependency_is_reported_with_a_suggestion(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "  importers:\n"
        "                yamll: {only: [app.other], reason: One module owns parsing.}",
    )

    report = check(root).report

    assert report.violations == ()
    assert report.configuration_diagnostics == (
        ConfigurationDiagnostic(
            "smelt.yml",
            "architecture.importers.yamll",
            f"yamll {_NO_MATCH}; did you mean yaml?",
        ),
    )


def test_an_import_beyond_the_top_level_package_is_no_suggestion(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "  importers:\n                yamll: {only: [app.other]}",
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
        "  importers:\n"
        "                pytest: {only: [app.other]}\n"
        "                some_lib: {only: [app.other]}\n"
        "                fancy: {only: [app.other]}\n"
        "                app.other: {only: [app.m]}",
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
    root = _project(
        tmp_path,
        "  importers:\n                yamll: {only: [app.other]}",
    )

    report = check(root, CheckOptions(paths=("app/m.py",))).report

    assert report.configuration_diagnostics == ()


def test_one_policy_governs_a_group_of_dependencies(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "  importers:\n"
        "                mcp-client:\n"
        "                  dependencies: [yaml, json5]\n"
        "                  only: [app.other]\n"
        "                  reason: The client owns parsing.",
        **{"app/other.py": "import yaml\nimport json5\n", "app/n.py": "import json5\n"},
    )

    found = violations(root, CheckOptions(select=("architecture/forbidden-importer",)))

    assert [(v.source_module, v.target_module) for v in found] == [
        ("app.m", "yaml"),
        ("app.n", "json5"),
    ]
    assert found[1].expected == {
        "dependency": "json5",
        "policy": "mcp-client",
        "only": ["app.other"],
        "reason": "The client owns parsing.",
        "source": "smelt.yml",
        "key": "architecture.importers.mcp-client",
    }


def test_a_dependency_belongs_to_one_importer_policy(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "  importers:\n"
        "                yaml: {only: [app.m]}\n"
        "                parsers: {dependencies: [yaml], only: [app.other]}",
    )

    with pytest.raises(
        ConfigError,
        match=r"yaml is governed by both importers\.yaml and importers\.parsers",
    ):
        check(root)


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
    cli: {default: deny}
    skills: {default: deny, allow: [yaml]}
    core: {default: deny}
  importers:
    yaml: {only: [app.*.files], indirect: INDIRECT}
"""


def _owned(tmp_path: Path, indirect: str, files: dict[str, str]) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": _OWNED.replace("INDIRECT", indirect),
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


@pytest.mark.parametrize(("indirect", "reported"), [("deny", True), ("allow", False)])
def test_layers_reach_an_owned_dependency_through_its_owner_only_when_allowed(
    tmp_path: Path, indirect: str, reported: bool
) -> None:
    root = _owned(tmp_path, indirect, {})

    found = violations(root, _LAYERS)

    assert [(v.code, v.source_module) for v in found] == (
        [("architecture/forbidden-layer-dependency", "app.cli")] if reported else []
    )


def test_a_path_around_the_owner_still_needs_a_grant(tmp_path: Path) -> None:
    root = _owned(
        tmp_path,
        "allow",
        {
            "app/cli.py": "import app.skills.loader\nimport app.core\n",
            "app/core.py": "import app.skills.other\n",
            "app/skills/other.py": "import yaml\n",
        },
    )

    found = violations(root, _LAYERS)

    assert sorted((v.code, v.source_module) for v in found) == [
        ("architecture/forbidden-importer", "app.skills.other"),
        ("architecture/forbidden-layer-dependency", "app.cli"),
        ("architecture/forbidden-layer-dependency", "app.core"),
        ("architecture/forbidden-layer-dependency", "app.core"),
    ]
    cli = next(v for v in found if v.source_module == "app.cli")
    assert [link.importer for link in cli.import_chain] == [
        "app.cli",
        "app.core",
        "app.skills.other",
    ]


def test_context_shows_the_effective_rule_for_other_layers(tmp_path: Path) -> None:
    root = _owned(tmp_path, "allow", {})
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

    assert (
        "Reach yaml only through app.*.files (smelt.yml); this layer needs no third_party grant for that"
        in rendered("app/cli.py")
    )
    assert "Direct importers of yaml (smelt.yml): app.*.files" in rendered(
        "app/skills/files.py"
    )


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
              importers:
                yaml: {only: [app.adapter]}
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
            "dotted module name",
            id="invalid-consumer",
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
