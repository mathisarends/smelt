from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """
version: 5
project:
  root_packages: [app]
style:
  forbidden_names: [utils, helpers]
"""


class TestForbiddenPackageName:
    def test_packages_and_modules(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": CONFIG,
                "app/__init__.py": "",
                "app/utils/__init__.py": "",
                "app/utils/text.py": "",
                "app/billing/__init__.py": "",
                "app/billing/helpers.py": "",
                "app/billing/useful.py": "",
            },
        )

        found = violations(
            root, CheckOptions(select=("layout/module-name-convention",))
        )

        assert codes_at(found) == [
            ("layout/module-name-convention", "app/billing/helpers.py", None),
            ("layout/module-name-convention", "app/utils/__init__.py", None),
        ]
        assert found[1].message == 'package name "utils" is not allowed (app.utils)'

    def test_only_the_declared_shared_package_is_exempt(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace("[utils, helpers]", "[shared, helpers]")
                + "architecture: {shared: [app.shared]}\n",
                "app/__init__.py": "",
                "app/shared/__init__.py": "",
                "app/shared/helpers.py": "",
                "app/orders/__init__.py": "",
                "app/orders/shared/__init__.py": "",
            },
        )
        found = violations(
            root, CheckOptions(select=("layout/module-name-convention",))
        )
        assert {item.path for item in found} == {
            "app/shared/helpers.py",
            "app/orders/shared/__init__.py",
        }

    def test_literal_layer_package_keeps_its_name_and_restrictions(
        self, tmp_path: Path
    ) -> None:
        config = (
            CONFIG
            + """
architecture:
  layers:
    domain: []
  layer_modules:
    domain: [app.utils]
  third_party:
    domain: {default: deny}
"""
        )
        root = write_project(
            tmp_path,
            {
                "smelt.yml": config,
                "app/__init__.py": "",
                "app/utils/__init__.py": "",
                "app/utils/helpers.py": "import fastapi\n",
                "app/other/__init__.py": "",
                "app/other/utils/__init__.py": "",
            },
        )
        rules = (
            "layout/module-name-convention",
            "architecture/forbidden-layer-dependency",
        )
        found = violations(root, CheckOptions(select=rules))
        assert {(item.code, item.path) for item in found} == {
            ("layout/module-name-convention", "app/utils/helpers.py"),
            ("layout/module-name-convention", "app/other/utils/__init__.py"),
            ("architecture/forbidden-layer-dependency", "app/utils/helpers.py"),
        }

    def test_no_names_configured(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "",
                "app/utils.py": "",
            },
        )

        assert (
            violations(root, CheckOptions(select=("layout/module-name-convention",)))
            == []
        )


MODULE_CONFIG = """
version: 5
project:
  root_packages: [app]
overrides:
  module-names:
    match: app
    style:
      private_modules: forbid
"""
MODULE_OPTIONS = CheckOptions(select=("layout/module-name-convention",))


def _module_project(
    root: Path, files: dict[str, str], config: str = MODULE_CONFIG
) -> Path:
    return write_project(root, {"smelt.yml": config, "app/__init__.py": "", **files})


class TestForbiddenPrivateModule:
    @pytest.mark.parametrize(
        "name", ["_service", "__service", "__service__", "_", "__", "__about__"]
    )
    def test_underscore_prefixed_module_names(self, tmp_path: Path, name: str) -> None:
        root = _module_project(tmp_path, {f"app/{name}.py": "VALUE = 1\n"})

        found = violations(root, MODULE_OPTIONS)

        assert codes_at(found) == [
            ("layout/module-name-convention", f"app/{name}.py", None)
        ]
        assert found[0].expected is not None
        assert found[0].expected["kind"] == "module"
        assert found[0].expected["contract"] == "module-names"

    @pytest.mark.parametrize(
        "name", ["_internal", "__internal", "__main__", "__init__"]
    )
    def test_packages_are_checked_once_without_inherited_child_noise(
        self, tmp_path: Path, name: str
    ) -> None:
        root = _module_project(
            tmp_path, {f"app/{name}/__init__.py": "", f"app/{name}/service.py": ""}
        )

        found = violations(root, MODULE_OPTIONS)

        assert codes_at(found) == [
            ("layout/module-name-convention", f"app/{name}/__init__.py", None)
        ]
        assert found[0].expected is not None
        assert found[0].expected["kind"] == "package"

    def test_special_python_files_and_private_helpers_are_valid(
        self, tmp_path: Path
    ) -> None:
        root = _module_project(
            tmp_path,
            {
                "app/__main__.py": "",
                "app/service.py": "def run(): return _prepare()\ndef _prepare(): return 1\nclass _State: pass\n",
                "app/order_store.py": "",
                "app/service_.py": "",
            },
        )

        assert violations(root, MODULE_OPTIONS) == []

    def test_exports_do_not_exempt_a_private_module_name(self, tmp_path: Path) -> None:
        root = _module_project(
            tmp_path,
            {
                "app/__init__.py": "from ._service import run as run\n",
                "app/_service.py": "__all__ = ['run']\ndef run(): pass\n",
            },
        )

        assert [v.source_module for v in violations(root, MODULE_OPTIONS)] == [
            "app._service"
        ]

    @pytest.mark.parametrize(
        "config",
        [
            "version: 5\nproject: {root_packages: [app]}\n",
            MODULE_CONFIG.replace("private_modules: forbid", "private_modules: allow"),
        ],
    )
    def test_default_and_explicit_allow_preserve_existing_behavior(
        self, tmp_path: Path, config: str
    ) -> None:
        root = _module_project(tmp_path, {"app/_service.py": ""}, config)

        assert violations(root, MODULE_OPTIONS) == []

    def test_inner_package_can_explicitly_allow_private_names(
        self, tmp_path: Path
    ) -> None:
        config = (
            MODULE_CONFIG
            + "  compatibility:\n    match: app._vendor\n    style:\n      private_modules: allow\n  "
        )
        root = _module_project(
            tmp_path,
            {
                "app/_vendor/__init__.py": "",
                "app/_vendor/_driver.py": "",
                "app/_service.py": "",
            },
            config,
        )

        assert [v.source_module for v in violations(root, MODULE_OPTIONS)] == [
            "app._service"
        ]

    def test_only_the_selected_packages_follow_the_policy(self, tmp_path: Path) -> None:
        root = _module_project(
            tmp_path,
            {
                "app/api/__init__.py": "",
                "app/api/_endpoint.py": "",
                "app/_compatibility.py": "",
            },
            MODULE_CONFIG.replace("match: app", "match: app.api"),
        )

        assert [v.source_module for v in violations(root, MODULE_OPTIONS)] == [
            "app.api._endpoint"
        ]

    def test_root_package_itself_is_checked(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": MODULE_CONFIG.replace("[app]", "[_app]").replace(
                    "match: app", "match: _app"
                ),
                "_app/__init__.py": "",
                "_app/service.py": "",
            },
        )

        assert [v.source_module for v in violations(root, MODULE_OPTIONS)] == ["_app"]

    def test_split_namespace_packages_are_reported_once(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": MODULE_CONFIG.replace(
                    "root_packages: [app]",
                    "root_packages: [app]\n  source_roots: [left, right]",
                ),
                "left/app/_internal/one.py": "",
                "right/app/_internal/two.py": "",
            },
        )

        found = violations(root, MODULE_OPTIONS)

        assert [v.source_module for v in found] == ["app._internal"]
        assert found[0].path == "left/app/_internal"

    def test_build_directory_spelling_is_not_a_module_name(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": MODULE_CONFIG.replace(
                    "root_packages: [app]",
                    "root_packages: [app]\n  source_roots: [_source]",
                ),
                "_source/app/service.py": "",
            },
        )

        assert violations(root, MODULE_OPTIONS) == []

    def test_excluded_source_is_not_checked(self, tmp_path: Path) -> None:
        root = _module_project(
            tmp_path,
            {"app/_generated.py": ""},
            MODULE_CONFIG.replace(
                "root_packages: [app]",
                "root_packages: [app]\n  exclude: [app/_generated.py]",
            ),
        )

        assert violations(root, MODULE_OPTIONS) == []

    def test_later_naming_policy_wins_for_same_package(self, tmp_path: Path) -> None:
        config = (
            MODULE_CONFIG
            + "  contradictory:\n    match: app\n    style:\n      private_modules: allow\n  "
        )
        root = _module_project(tmp_path, {"app/_service.py": ""}, config)

        assert violations(root, MODULE_OPTIONS) == []


CLASS_CONFIG = """
version: 5
project:
  root_packages: [app]
overrides:
  class-names:
    match: app
    rules: {modeling/forbidden-class-affix: on}
"""
CLASS_OPTIONS = CheckOptions(select=("modeling/forbidden-class-affix",))


def test_class_affix_policy_reports_configured_words_and_honors_overrides(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                rules: {modeling/forbidden-class-affix: on}
                style:
                  forbidden_class_affixes: [Data, Info]
                overrides:
                  legacy: {match: app.legacy, style: {forbidden_class_affixes: []}}
                """,
            "app/__init__.py": "",
            "app/records.py": """
                class RouteInfo: ...
                class DataSource: ...
                class RouteBase: ...
                class Dataset: ...
                class Metadata: ...
                class Data: ...
                """,
            "app/legacy/__init__.py": "class RouteInfo: ...",
        },
    )
    found = violations(root, CLASS_OPTIONS)
    assert codes_at(found) == [
        ("modeling/forbidden-class-affix", "app/records.py", 1),
        ("modeling/forbidden-class-affix", "app/records.py", 2),
    ]
    assert [item.expected for item in found] == [
        {
            "class": "RouteInfo",
            "forbidden_affix": "Info",
            "position": "suffix",
            "automatic_rename": False,
        },
        {
            "class": "DataSource",
            "forbidden_affix": "Data",
            "position": "prefix",
            "automatic_rename": False,
        },
    ]


@pytest.mark.parametrize(
    "name", ["MessageBase", "_MessageBase", "__MessageBase", "RepositoryBase"]
)
def test_base_suffix_definitions_are_reported_without_renaming(
    tmp_path: Path, name: str
) -> None:
    source = f"class {name}: pass\n"
    root = _module_project(tmp_path, {"app/service.py": source}, CLASS_CONFIG)
    [finding] = violations(
        root, CheckOptions(select=("modeling/forbidden-class-affix",))
    )
    assert codes_at([finding]) == [
        ("modeling/forbidden-class-affix", "app/service.py", 1)
    ]
    assert finding.expected == {
        "forbidden_affix": "Base",
        "position": "suffix",
        "class": name,
        "automatic_rename": False,
    }
    assert (root / "app/service.py").read_text() == source


def test_suffix_convention_is_opt_in_and_preserves_imports_and_nearby_names(
    tmp_path: Path,
) -> None:
    root = _module_project(
        tmp_path,
        {
            "app/service.py": "from external import MessageBase\nclass Message(MessageBase): pass\nclass Database: pass\nclass Base64: pass\n"
        },
        CLASS_CONFIG,
    )
    assert violations(root, CLASS_OPTIONS) == []
    plain = "version: 5\nproject: {root_packages: [app]}\n"
    write_project(
        root, {"smelt.yml": plain, "app/service.py": "class MessageBase: pass\n"}
    )
    assert violations(root) == []
    write_project(
        root,
        {"smelt.yml": plain + "rules: {modeling/forbidden-class-affix: on}\n"},
    )
    assert [v.code for v in violations(root)] == ["modeling/forbidden-class-affix"]


def test_suffix_package_override_and_suppression(tmp_path: Path) -> None:
    config = CLASS_CONFIG.replace(
        "modeling/forbidden-class-affix: on",
        "modeling/forbidden-class-affix: off",
    )
    root = _module_project(
        tmp_path, {"app/service.py": "class MessageBase: pass\n"}, config
    )
    assert (
        violations(root, CheckOptions(select=("modeling/forbidden-class-affix",))) == []
    )
    write_project(
        root,
        {
            "smelt.yml": CLASS_CONFIG,
            "app/service.py": "class MessageBase:  # smelt: ignore[modeling/forbidden-class-affix] -- Published plugin abstraction name.\n    pass\n",
        },
    )
    assert (
        violations(root, CheckOptions(select=("modeling/forbidden-class-affix",))) == []
    )


def test_suffix_checks_nested_and_local_definitions_but_not_tests(
    tmp_path: Path,
) -> None:
    root = _module_project(
        tmp_path,
        {
            "app/service.py": "class Container:\n    class MessageBase: pass\ndef create():\n    class LocalBase: pass\n",
            "tests/test_service.py": "class TestBase: pass\n",
        },
        CLASS_CONFIG,
    )
    assert codes_at(
        violations(root, CheckOptions(select=("modeling/forbidden-class-affix",)))
    ) == [
        ("modeling/forbidden-class-affix", "app/service.py", 2),
        ("modeling/forbidden-class-affix", "app/service.py", 4),
    ]


class TestBaseClassPrefix:
    def test_definitions_are_reported_at_the_class_without_renaming(
        self, tmp_path: Path
    ) -> None:
        source = "@decorate\nclass BaseService:\n    pass\n"
        root = _module_project(tmp_path, {"app/service.py": source}, CLASS_CONFIG)

        found = violations(root)

        assert codes_at(found) == [
            ("modeling/forbidden-class-affix", "app/service.py", 2)
        ]
        assert found[0].column == 1
        assert found[0].source_module == "app.service"
        assert found[0].expected == {
            "forbidden_affix": "Base",
            "position": "prefix",
            "class": "BaseService",
            "automatic_rename": False,
        }
        assert (root / "app/service.py").read_text(encoding="utf-8") == source

    def test_service_without_the_forbidden_prefix_is_valid(
        self, tmp_path: Path
    ) -> None:
        root = _module_project(
            tmp_path, {"app/service.py": "class Service: pass\n"}, CLASS_CONFIG
        )

        assert violations(root) == []

    def test_nested_local_and_conditional_definitions_are_checked(
        self, tmp_path: Path
    ) -> None:
        root = _module_project(
            tmp_path,
            {
                "app/service.py": "class Container:\n    class BaseNested: pass\ndef create():\n    class _BaseLocal: pass\nif enabled:\n    class BaseConditional: pass\n",
            },
            CLASS_CONFIG,
        )

        found = violations(root)

        assert codes_at(found) == [
            ("modeling/forbidden-class-affix", "app/service.py", 2),
            ("modeling/forbidden-class-affix", "app/service.py", 4),
            ("modeling/forbidden-class-affix", "app/service.py", 6),
        ]
        assert [v.column for v in found] == [5, 5, 5]

    def test_imports_aliases_inheritance_functions_and_tests_are_valid(
        self, tmp_path: Path
    ) -> None:
        root = _module_project(
            tmp_path,
            {
                "app/service.py": "from pydantic import BaseModel\nfrom external import Service as BaseService\nclass Service(BaseModel): pass\nBaseAlias = Service\ndef BaseFactory(): return Service()\n",
                "tests/test_service.py": "class BaseTestService: pass\n",
            },
            CLASS_CONFIG,
        )

        assert violations(root) == []

    def test_default_is_off_and_explicit_selection_activates_the_rule(
        self, tmp_path: Path
    ) -> None:
        root = _module_project(
            tmp_path,
            {"app/service.py": "class BaseService: pass\n"},
            "version: 5\nproject: {root_packages: [app]}\n",
        )

        assert violations(root) == []
        assert codes_at(
            violations(root, CheckOptions(select=("modeling/forbidden-class-affix",)))
        ) == [("modeling/forbidden-class-affix", "app/service.py", 1)]

    def test_closest_package_off_override_and_reactivation(
        self, tmp_path: Path
    ) -> None:
        config = (
            CLASS_CONFIG
            + "  compatibility:\n    match: app.compat\n    rules: {modeling/forbidden-class-affix: off}\n"
            + "  modern:\n    match: app.compat.modern\n    rules: {modeling/forbidden-class-affix: on}\n"
        )
        root = _module_project(
            tmp_path,
            {
                "app/service.py": "class BaseService: pass\n",
                "app/compat/__init__.py": "class BaseLegacy: pass\n",
                "app/compat/legacy.py": "class BaseLegacy: pass\n",
                "app/compat/modern/__init__.py": "class BaseModern: pass\n",
            },
            config,
        )

        assert codes_at(violations(root)) == [
            ("modeling/forbidden-class-affix", "app/compat/modern/__init__.py", 1),
            ("modeling/forbidden-class-affix", "app/service.py", 1),
        ]

    def test_only_matching_packages_and_included_source_are_checked(
        self, tmp_path: Path
    ) -> None:
        config = CLASS_CONFIG.replace("match: app", "match: app.api").replace(
            "root_packages: [app]",
            "root_packages: [app]\n  exclude: [app/api/generated.py]",
        )
        root = _module_project(
            tmp_path,
            {
                "app/service.py": "class BaseService: pass\n",
                "app/api/__init__.py": "class BaseEndpoint: pass\n",
                "app/api/generated.py": "class BaseGenerated: pass\n",
            },
            config,
        )

        assert codes_at(violations(root)) == [
            ("modeling/forbidden-class-affix", "app/api/__init__.py", 1)
        ]

    def test_global_rule_activation_needs_no_additional_policy(
        self, tmp_path: Path
    ) -> None:
        root = _module_project(
            tmp_path,
            {"app/service.py": "class BaseService: pass\n"},
            "version: 5\nproject: {root_packages: [app]}\nrules: {modeling/forbidden-class-affix: on}\n",
        )

        assert codes_at(violations(root)) == [
            ("modeling/forbidden-class-affix", "app/service.py", 1)
        ]

    def test_explicit_off_wins_over_selection(self, tmp_path: Path) -> None:
        root = _module_project(
            tmp_path,
            {"app/service.py": "class BaseService: pass\n"},
            CLASS_CONFIG.replace(
                "modeling/forbidden-class-affix: on",
                "modeling/forbidden-class-affix: off",
            ),
        )

        assert violations(root, CLASS_OPTIONS) == []

    def test_later_package_override_disables_a_rule(self, tmp_path: Path) -> None:
        root = _module_project(
            tmp_path,
            {"app/service.py": "class BaseService: pass\n"},
            CLASS_CONFIG
            + "  contradictory:\n    match: app\n    rules: {modeling/forbidden-class-affix: off}\n",
        )

        assert violations(root, CLASS_OPTIONS) == []


PREFIX = "layout/duplicate-module-prefix"
PARTS = "layout/excess-module-name-parts"
NAME_HINTS_CONFIG = """version: 5
project: {root_packages: [app], test_roots: [tests]}
"""


class TestModuleNameParts:
    def test_counts_nonempty_parts_of_source_stems_only(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": NAME_HINTS_CONFIG,
                "app/oauth_state_cookies.py": "",
                "app/_oauth__popup_.py": "",
                "app/__main__.py": "",
                "app/__special_module_name__.py": "",
                "app/very_long_package/__init__.py": "",
                "app/very_long_package/short.py": "",
                "tests/test_oauth_state_cookies.py": "",
            },
        )

        assert violations(root) == []
        [finding] = violations(root, CheckOptions(select=(PARTS,)))
        assert codes_at([finding]) == [(PARTS, "app/oauth_state_cookies.py", None)]
        assert finding.expected == {
            "max_module_name_parts": 2,
            "count": 3,
            "automatic_rename": False,
        }
        assert finding.fix is None

    def test_package_limit_applies_to_enabled_rule(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": NAME_HINTS_CONFIG
                + f"""rules:
  {PARTS}: {{state: on, max: 3}}
overrides:
  - match: app.presentation
    rules: {{{PARTS}: {{max: 1}}}}
  - match: app.presentation.legacy
    rules: {{{PARTS}: off}}
""",
                "app/oauth_state_cookies.py": "",
                "app/presentation/oauth_popup.py": "",
                "app/presentation/legacy/oauth_popup.py": "",
                "app/presentation/cookies.py": "",
            },
        )

        [finding] = violations(root)
        assert codes_at([finding]) == [(PARTS, "app/presentation/oauth_popup.py", None)]
        assert finding.expected is not None
        assert finding.expected["max_module_name_parts"] == 1

    def test_rejects_zero_parts(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": NAME_HINTS_CONFIG
                + f"rules: {{{PARTS}: {{state: on, max: 0}}}}\n",
                "app/model.py": "",
            },
        )
        with pytest.raises(ConfigError, match="max must be at least 1"):
            violations(root)


class TestDuplicateModulePrefix:
    @pytest.mark.parametrize(("policy", "count"), [("include", 1), ("ignore", 0)])
    def test_import_graph_type_checking_policy(
        self, tmp_path: Path, policy: str, count: int
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": NAME_HINTS_CONFIG
                + f"architecture:\n  import_graph: {{type_checking: {policy}}}\n",
                "app/_agent_input.py": "",
                "app/agent_events.py": "",
                "app/runner.py": (
                    "from typing import TYPE_CHECKING\n"
                    "import app._agent_input\n"
                    "if TYPE_CHECKING:\n    import app.agent_events\n"
                ),
            },
        )

        assert len(violations(root, CheckOptions(select=(PREFIX,)))) == count

    def test_one_finding_per_prefix_with_direct_import_evidence(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": NAME_HINTS_CONFIG,
                "app/auth/oauth_popup.py": "class Popup: pass\n",
                "app/auth/oauth_state_cookies.py": "",
                "app/auth/oauth_alone.py": "",
                "app/auth/router.py": (
                    "from .oauth_popup import Popup as Response\n"
                    "from . import oauth_state_cookies as cookies\n"
                    "import app.auth.oauth_popup\n"
                ),
                "app/second.py": "from app.auth import oauth_state_cookies, oauth_popup\n",
                "app/other.py": "import app.auth.oauth_alone\n",
            },
        )

        assert violations(root) == []
        [finding] = violations(root, CheckOptions(select=(PREFIX,)))
        assert codes_at([finding]) == [(PREFIX, "app/auth/oauth_popup.py", None)]
        assert finding.source_module == "app.auth.oauth_popup"
        modules = ["app.auth.oauth_popup", "app.auth.oauth_state_cookies"]
        assert finding.expected == {
            "prefix": "oauth",
            "imports_by_importer": {"app.auth.router": modules, "app.second": modules},
            "automatic_rename": False,
        }
        assert "app.auth.router" in finding.message
        assert "oauth_state_cookies" in finding.message
        assert finding.fix is None

    def test_requires_distinct_siblings_and_a_shared_source_importer(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": NAME_HINTS_CONFIG + f"rules: {{{PREFIX}: on}}\n",
                "app/export_pdf.py": "",
                "app/export_spotify.py": "",
                "app/export_json/__init__.py": "",
                "app/exported_pdf.py": "",
                "app/export.py": "",
                "app/other/export_html.py": "",
                "app/__init__.py": "from . import export_pdf, export_spotify\n",
                "app/a.py": (
                    "import app.export_pdf as pdf\n"
                    "from app import export_pdf, export_json, exported_pdf, export\n"
                    "from app.other import export_html\n"
                    "import external.export_spotify\n"
                ),
                "app/b.py": "import app.export_spotify\n",
                "tests/test_exports.py": "from app import export_pdf, export_spotify\n",
            },
        )

        assert violations(root) == []


REDUNDANT_CONFIG = """version: 5
project: {root_packages: [backend]}
rules: {layout/redundant-module-name: on}
"""
REDUNDANT_PATH = "backend/features/cars/application/car_exporter.py"


class TestRedundantModuleName:
    def test_issue_94_example_and_valid_neighbor(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": REDUNDANT_CONFIG,
                REDUNDANT_PATH: "",
                "backend/features/cars/application/importer.py": "",
            },
        )

        [finding] = violations(root)

        assert codes_at([finding]) == [
            ("layout/redundant-module-name", REDUNDANT_PATH, None)
        ]
        assert finding.source_module == "backend.features.cars.application.car_exporter"
        assert finding.expected == {
            "ancestor": "backend.features.cars",
            "repeated_name": "car",
            "suggested_name": "exporter.py",
            "automatic_rename": False,
        }
        assert (root / REDUNDANT_PATH).is_file()
        assert not (root / REDUNDANT_PATH).with_name("exporter.py").exists()

    @pytest.mark.parametrize(
        ("package", "filename", "suggested"),
        [
            ("cars", "cars_exporter", "exporter.py"),
            ("cars", "exporter_car", "exporter.py"),
            ("cars", "exporter_cars", "exporter.py"),
            ("cars", "_car_exporter", "_exporter.py"),
            ("purchase_orders", "purchase_order_exporter", "exporter.py"),
            ("purchase_orders", "purchase_orders_exporter", "exporter.py"),
            ("status", "status_report", "report.py"),
            ("_cars", "car_exporter", "exporter.py"),
        ],
    )
    def test_whole_ancestor_names_at_either_end(
        self, tmp_path: Path, package: str, filename: str, suggested: str
    ) -> None:
        path = f"backend/{package}/{filename}.py"
        root = write_project(tmp_path, {"smelt.yml": REDUNDANT_CONFIG, path: ""})

        [finding] = violations(root)

        assert codes_at([finding]) == [("layout/redundant-module-name", path, None)]
        assert finding.expected is not None
        assert finding.expected["suggested_name"] == suggested

    @pytest.mark.parametrize(
        "path",
        [
            "backend/cars/cartridge.py",
            "backend/cars/car.py",
            "backend/cars/car_class.py",
            "backend/people/person_exporter.py",
            "backend/status/statu_exporter.py",
            "backend/cars/car_exporter/__init__.py",
            "backend/main/__main__.py",
            "tests/cars/test_car_exporter.py",
        ],
    )
    def test_valid_neighbors_and_out_of_scope_names(
        self, tmp_path: Path, path: str
    ) -> None:
        root = write_project(
            tmp_path,
            {"smelt.yml": REDUNDANT_CONFIG, "backend/__init__.py": "", path: ""},
        )

        assert violations(root) == []

    @pytest.mark.parametrize(
        "selector",
        ["layout/redundant-module-name", "layout"],
    )
    def test_opt_in_selection_without_architecture_policy(
        self, tmp_path: Path, selector: str
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": REDUNDANT_CONFIG.split("rules:", maxsplit=1)[0],
                REDUNDANT_PATH: "",
            },
        )

        assert violations(root) == []
        assert codes_at(violations(root, CheckOptions(select=(selector,)))) == [
            ("layout/redundant-module-name", REDUNDANT_PATH, None)
        ]
        assert (
            violations(
                root,
                CheckOptions(
                    select=(selector,), ignore=("layout/redundant-module-name",)
                ),
            )
            == []
        )

    def test_closest_package_override_and_file_suppression(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": REDUNDANT_CONFIG
                + """overrides:
  compatibility:
    match: backend.features.cars
    rules: {layout/redundant-module-name: off}
  modern:
    match: backend.features.cars.application
    rules: {layout/redundant-module-name: on}
ignore: [{rule: layout/redundant-module-name, paths: [backend/features/cars/application/car_api.py], reason: Published path}]
""",
                REDUNDANT_PATH: "",
                "backend/features/cars/car_legacy.py": "",
                "backend/features/cars/application/car_api.py": "",
            },
        )

        [finding] = violations(
            root, CheckOptions(select=("layout/redundant-module-name",))
        )

        assert finding.path == REDUNDANT_PATH

    def test_source_roots_and_excluded_files_are_not_context(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """version: 5
project:
  root_packages: [backend]
  source_roots: [cars]
  exclude: [cars/backend/cars/car_generated.py]
rules: {layout/redundant-module-name: on}
""",
                "cars/backend/car_exporter.py": "",
                "cars/backend/cars/car_generated.py": "",
            },
        )

        assert violations(root) == []

    @pytest.mark.parametrize("occupied", ["exporter.py", "exporter/__init__.py"])
    def test_an_occupied_shorter_name_is_not_suggested(
        self, tmp_path: Path, occupied: str
    ) -> None:
        sibling = f"{REDUNDANT_PATH.rpartition('/')[0]}/{occupied}"
        root = write_project(
            tmp_path,
            {"smelt.yml": REDUNDANT_CONFIG, REDUNDANT_PATH: "", sibling: ""},
        )

        [finding] = violations(root)
        assert finding.expected is not None
        assert finding.expected["suggested_name"] is None
