from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.context import AnalysisContext
from smelt.config import ConfigError, load_config
from smelt.config.locations import config_files
from smelt.engine.check import CheckOptions
from tests.config.conftest import ROOT, workspace
from tests.helpers import instructions, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


_POLICY = (
    "version: 5\nproject: {root_packages: [app]}\narchitecture: .smelt/layout.smelt\n"
)


_LAYOUT = """\
root app
features units
layers {
    api -> []
    core -> []
    use -> core, api
    driver -> use, api
    ui -> use
}
between features {
    use -> api
    driver -> api
}
dependencies {
    orders -> items
    cart -> orders
}
public {
    feature * -> api
}
external {
    core -> []
    use -> attrs
    driver -> []
}
"""
_CROSS = "architecture/cross-feature-import"
_PRIVATE = "api/forbidden-module-import"
_LAYER = "architecture/forbidden-layer-dependency"


def test_file_inherits_graph_and_unset_external_defaults(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY + "extends: base.yml\n",
            "base.yml": """
                architecture:
                  default_third_party: deny
                  import_graph: {transitive: true, cycles: [modules]}
            """,
            ".smelt/layout.smelt": """
                # No reserved names and no declaration order
                dependencies { store -> accounts }
                external {
                    use -> pydantic, structlog
                    adapter -> *
                    boundary -> []
                }
                layers {
                    boundary -> []
                    use -> boundary
                    adapter -> use, boundary
                    model -> []
                }
                features sub.units
                root app
                between features {
                    use -> boundary
                    adapter -> boundary
                }
            """,
        },
    )

    loaded = load_config(tmp_path / "smelt.yml")
    architecture = loaded.config.architecture
    source = tmp_path / ".smelt/layout.smelt"

    assert architecture.import_graph.transitive
    assert architecture.import_graph.cycles == ("modules",)
    assert architecture.features is not None
    assert architecture.features.root == "app.sub.units"
    assert architecture.layers["model"].third_party.default == "deny"
    assert architecture.layers["boundary"].third_party.default == "deny"
    assert architecture.layers["adapter"].third_party.default == "allow"
    assert architecture.layers["use"].third_party.allow == ("pydantic", "structlog")
    assert architecture.cross_feature.labels() == [
        "store.adapter -> accounts.boundary",
        "store.use -> accounts.boundary",
    ]
    assert loaded.source_for("architecture.layers.use") == source.as_posix()
    assert (
        loaded.source_for("architecture.import_graph")
        == (tmp_path / "base.yml").as_posix()
    )
    assert loaded.inputs == (tmp_path / "base.yml", source, tmp_path / "smelt.yml")
    assert config_files(loaded.path).project == (tmp_path / "base.yml", loaded.path)


def test_group_prefixes_use_the_most_specific_binding(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY,
            ".smelt/layout.smelt": """
                root app
                groups {
                    api = errors, models
                    plugins = models.adapter
                }
                layers {
                    api -> []
                    kernel -> api
                    plugins -> api, kernel
                }
                public { package models -> ., references }
            """,
            "app/__init__.py": "",
            "app/models/__init__.py": "",
            "app/models/adapter.py": "",
            "app/errors.py": "",
            "app/kernel.py": "",
        },
    )
    loaded = load_config(tmp_path / "smelt.yml")
    model = AnalysisContext(tmp_path, loaded.config).model

    assert model.modules["app.models"].layer == "api"
    assert model.modules["app.errors"].layer == "api"
    assert model.modules["app.models.adapter"].layer == "plugins"
    assert model.modules["app.kernel"].layer == "kernel"
    assert loaded.config.architecture.packages["app.models"].public == (
        ".",
        "references",
    )


def test_a_member_resolves_its_own_layout_and_retains_workspace_defaults(
    tmp_path: Path,
) -> None:
    workspace(
        tmp_path,
        {
            "smelt.yml": ROOT + "architecture: {default_third_party: deny}\n",
            "services/api/smelt.yml": "architecture: .smelt/layout.smelt\n",
            "services/api/.smelt/layout.smelt": "root api\nlayers { core -> [] }\n",
        },
    )

    loaded = load_config(tmp_path / "services/api/smelt.yml")
    scope = loaded.config.members["services/api"].architecture
    source = tmp_path / "services/api/.smelt/layout.smelt"

    assert scope is not None
    assert scope.layers["core"].modules == ("api.core",)
    assert scope.layers["core"].third_party.default == "deny"
    assert (
        loaded.source_for("members.services/api.architecture.layers.core")
        == source.as_posix()
    )
    assert source in loaded.inputs


@pytest.mark.parametrize(
    ("declaration", "problem"),
    [
        ("root other", "duplicate 'root'"),
        ("layers {}", "at least one layer"),
        ("paths {}", "unknown block"),
        ("layers { api -> other }", "unknown layer 'other'"),
        ("layers { api -> []", "expected a new line"),
        ("layers {\n api -> []", "unclosed 'layers'"),
        ("layers { api -> [] }\nlayers {}", "duplicate 'layers'"),
        ("layers { api -> api, api }", "duplicate target"),
        ("layers { api -> [], use }", "on its own"),
        ("layers { api -> [] }\nexternal { api -> *, attrs }", "on its own"),
        ("dependencies { a -> b }", "requires a 'features' package"),
        ("public { feature * -> api }", "requires a 'features' package"),
        ("features units\ndependencies { a -> a }", "inside a feature"),
        ("wiring { units.**.provider }", "invalid wiring module"),
        ("transitive yes", "expected true or false"),
        ("groups { invalid -> lib }", "expected one source"),
        ("import os", "unknown declaration"),
    ],
)
def test_invalid_declarations_include_file_line_and_column(
    tmp_path: Path, declaration: str, problem: str
) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": _POLICY, ".smelt/layout.smelt": f"root app\n{declaration}\n"},
    )
    with pytest.raises(ConfigError) as error:
        load_config(tmp_path / "smelt.yml")

    assert problem in str(error.value)
    assert ".smelt/layout.smelt:" in str(error.value)
    assert ":1:" in str(error.value)


@pytest.mark.parametrize(
    "reference",
    [
        "../parent.smelt",
        "/absolute.smelt",
        "https://example.org/a.smelt",
        "C:/file.smelt",
        "file.yml",
    ],
)
def test_references_are_local_to_the_owner(tmp_path: Path, reference: str) -> None:
    write_project(
        tmp_path, {"smelt.yml": _POLICY.replace(".smelt/layout.smelt", reference)}
    )
    with pytest.raises(ConfigError, match="local relative"):
        load_config(tmp_path / "smelt.yml")


@pytest.mark.parametrize(
    "field",
    [
        "layers: {api: []}",
        "cross_feature: {default: allow}",
        "third_party: {api: allow}",
        "features: {root: app.other}",
        "layer_modules: {api: [app.units.orders]}",
    ],
)
def test_a_file_and_inline_policy_cannot_both_own_the_same_boundary(
    tmp_path: Path, field: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY.replace(
                "architecture: .smelt/layout.smelt",
                f"architecture:\n  file: .smelt/layout.smelt\n  {field}",
            ),
            ".smelt/layout.smelt": "root app\nfeatures units\nlayers { api -> [] }\n",
        },
    )
    with pytest.raises(ConfigError, match="conflicts with the architecture file"):
        load_config(tmp_path / "smelt.yml")


def test_missing_document_is_a_configuration_error(tmp_path: Path) -> None:
    write_project(tmp_path, {"smelt.yml": _POLICY})
    with pytest.raises(ConfigError, match=r"cannot read .*\.smelt/layout\.smelt"):
        load_config(tmp_path / "smelt.yml")


def test_inherited_layout_uses_its_own_directory_and_keeps_its_grants(
    tmp_path: Path,
) -> None:
    config = tmp_path / "smelt.yml"
    policy = _POLICY.replace(
        "architecture: .smelt/layout.smelt", "extends: base/base.yml"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": policy + "architecture: {default_third_party: deny}\n",
            "base/base.yml": "architecture: layout.smelt\n",
            "base/layout.smelt": _LAYOUT,
        },
    )
    loaded = load_config(config)
    assert (
        loaded.source_for("architecture.cross_feature.allow[0]")
        == (tmp_path / "base/layout.smelt").as_posix()
    )
    assert loaded.config.architecture.layers["ui"].third_party.default == "deny"

    config.write_text(
        policy + "architecture: {cross_feature: {default: allow}}\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="already declared in the inherited"):
        load_config(config)

    config.write_text(policy + "architecture: another.smelt\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="only one architecture file"):
        load_config(config)


def _project(root: Path, files: dict[str, str], *, layout: str = _LAYOUT) -> None:
    write_project(
        root,
        {
            "smelt.yml": _POLICY,
            ".smelt/layout.smelt": layout,
            "app/__init__.py": "",
            "app/units/__init__.py": "",
            "app/units/items/__init__.py": "",
            "app/units/items/api/__init__.py": "",
            "app/units/items/api/details.py": "",
            "app/units/items/core.py": "",
            "app/units/orders/__init__.py": "",
            "app/units/orders/api.py": "",
            "app/units/orders/core.py": "",
            "app/units/orders/use.py": "",
            "app/units/cart/__init__.py": "",
            "app/units/new/__init__.py": "",
            **files,
        },
    )


@pytest.mark.parametrize(
    ("origin", "target", "expected"),
    [
        ("orders.use", "orders.core", []),
        ("orders.core", "orders.use", [_LAYER]),
        ("orders.use", "items.api", []),
        ("orders.use", "items.api.details", [_PRIVATE]),
        ("orders.use", "items.core", [_PRIVATE, _CROSS]),
        ("orders.ui", "items.api", [_CROSS]),
        ("cart.use", "items.api", [_CROSS]),
        ("new.use", "items.api", [_CROSS]),
        ("items.use", "orders.api", [_CROSS]),
        ("orders.use", "orders.api", []),
    ],
)
def test_direct_imports_obey_three_independent_boundaries(
    tmp_path: Path, origin: str, target: str, expected: list[str]
) -> None:
    file = f"app/units/{origin.replace('.', '/')}.py"
    _project(tmp_path, {file: f"import app.units.{target}\n"})

    assert [v.rule for v in violations(tmp_path)] == expected


def test_a_denied_layer_reports_both_rules(tmp_path: Path) -> None:
    _project(tmp_path, {"app/units/orders/use.py": "import app.units.items.core\n"})

    private, cross = violations(tmp_path)

    assert private.hint is not None
    assert ".smelt/layout.smelt:19" in private.hint
    assert cross.hint is not None
    assert ".smelt/layout.smelt:15" in cross.hint
    assert ".smelt/layout.smelt:11" in cross.hint
    assert "api" in cross.hint


def test_guidance_lists_only_the_current_importers_targets(tmp_path: Path) -> None:
    _project(tmp_path, {})

    granted = instructions(tmp_path, "app.units.orders.use")[_CROSS]
    denied = instructions(tmp_path, "app.units.orders.core")[_CROSS]

    assert "items.api" in granted
    assert "orders.api" not in granted
    assert "orders.driver" not in granted
    assert "import no other feature" in denied


def test_importing_a_submodule_from_a_public_package_is_still_private(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        {"app/units/orders/use.py": "from app.units.items.api import details\n"},
    )
    (finding,) = violations(tmp_path)
    assert finding.rule == _PRIVATE
    assert finding.target_module == "app.units.items.api.details"


@pytest.mark.parametrize("row", ["orders -> itmes", "itmes -> []"])
def test_unknown_dependency_reports_its_declaration_once(
    tmp_path: Path, row: str
) -> None:
    _project(tmp_path, {}, layout=_LAYOUT.replace("orders -> items", row))

    with pytest.raises(ConfigError) as error:
        violations(tmp_path)

    message = str(error.value)
    assert message.count('unknown feature "itmes"') == 1
    assert 'did you mean "items"' in message
    assert ".smelt/layout.smelt:15" in message
    assert "cross_feature.allow" not in message


def test_optional_layers_and_public_entries_are_independent_of_presence(
    tmp_path: Path,
) -> None:
    _project(tmp_path, {}, layout=_LAYOUT + "required { feature * -> api }\n")

    assert {v.target_module for v in violations(tmp_path)} == {
        "app.units.cart.api",
        "app.units.new.api",
    }


def test_an_exception_changes_only_its_declared_edge_and_never_opens_a_package(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        {
            "app/units/orders/ui.py": "import app.units.items.api.details\n",
            "app/units/orders/use.py": "import app.units.items.api\n",
            "app/units/orders/driver.py": "import app.units.items.api\n",
        },
        layout=_LAYOUT
        + """
exceptions {
    allow orders.ui -> items.api
    deny orders.driver -> items.api
}
""",
    )
    assert [(v.rule, v.source_module) for v in violations(tmp_path)] == [
        (_CROSS, "app.units.orders.driver"),
        (_PRIVATE, "app.units.orders.ui"),
    ]


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        ("allow cart.ui -> items.api", "in dependencies"),
        ("allow orders.ui -> items.bad", "unknown layer"),
        ("allow orders.use -> items.api", "redundant"),
        ("allow orders.ui -> items.api\ndeny orders.ui -> items.api", "conflicting"),
        ("deny orders.driver -> items.api, items.core", "exactly one target"),
    ],
)
def test_exceptions_cannot_create_ambiguous_permissions(
    tmp_path: Path, exception: str, message: str
) -> None:
    _project(tmp_path, {}, layout=_LAYOUT + f"exceptions {{\n{exception}\n}}\n")

    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path / "smelt.yml")


def test_indirect_reachability_is_an_explicit_option(tmp_path: Path) -> None:
    layout = _LAYOUT.replace("use -> api", "use -> api\n    api -> api")
    _project(
        tmp_path,
        {
            "app/units/orders/api.py": "import app.units.items.api\n",
            "app/units/cart/use.py": "import app.units.orders.api\n",
        },
        layout=layout,
    )
    assert violations(tmp_path) == []

    write_project(tmp_path, {".smelt/layout.smelt": layout + "transitive true\n"})
    (finding,) = violations(tmp_path, CheckOptions(select=(_CROSS,)))

    assert finding.source_module == "app.units.cart.use"
    assert finding.target_module == "app.units.items.api"
    assert [link.imported for link in finding.import_chain] == [
        "app.units.orders.api",
        "app.units.items.api",
    ]


def test_registration_and_providers_do_not_open_foreign_modules(tmp_path: Path) -> None:
    _project(
        tmp_path,
        {
            "app/main.py": "import app.units.orders.register\nimport app.units.orders.driver.db\n",
            "app/units/orders/register.py": "import app.units.orders.driver.provider\n",
            "app/units/orders/driver/__init__.py": "",
            "app/units/orders/driver/provider.py": """
                import app.units.orders.core
                import app.units.items.api
                import app.units.items.core
                import attrs
            """,
            "app/units/orders/driver/db.py": "",
            "app/units/orders/use.py": "import app.units.orders.register\n",
            "app/central.py": "import app.units.items.api\n",
        },
        layout=_LAYOUT
        + """
composition { main }
wiring {
    units.*.register
    units.*.driver.provider
    central
}
""",
    )

    found = violations(tmp_path)
    assert [(v.source_module, v.line, v.rule) for v in found] == [
        ("app.central", 1, "architecture/shared-imports-feature"),
        ("app.main", 2, _PRIVATE),
        ("app.units.orders.driver.provider", 3, _PRIVATE),
        ("app.units.orders.driver.provider", 3, _CROSS),
        ("app.units.orders.driver.provider", 4, _LAYER),
        ("app.units.orders.use", 1, "architecture/composition-root-leak"),
    ]
    assert ".smelt/layout.smelt:" in (found[0].hint or "")
    assert ".smelt/layout.smelt:" in (found[-1].hint or "")


def test_a_root_with_direct_feature_packages_can_have_a_main_module(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY,
            ".smelt/layout.smelt": """
                root app
                features .
                layers { api -> [] }
                public { feature * -> api }
                composition { main }
                wiring { *.register }
            """,
            "app/__init__.py": "",
            "app/main.py": "import app.orders.register\nimport app.orders.private\n",
            "app/orders/__init__.py": "",
            "app/orders/register.py": "",
            "app/orders/private.py": "",
        },
    )
    (finding,) = violations(tmp_path, CheckOptions(select=(_PRIVATE,)))
    assert finding.target_module == "app.orders.private"
    path = tmp_path / ".smelt/layout.smelt"
    path.write_text(
        path.read_text("utf-8").replace("{ main }", "{ orders }"), encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="is a feature package"):
        violations(tmp_path)


def test_standard_library_and_declared_external_names_are_independent(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        {
            "app/units/orders/use.py": "import pathlib\nimport attrs.validators\nimport pydantic\n"
        },
    )
    (finding,) = violations(tmp_path)

    assert finding.rule == _LAYER
    assert finding.line == 3
    assert finding.target_module == "pydantic"
