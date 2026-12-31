from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import LAYERED_CONFIG, check, coverage_of, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

ONLY_ARC001 = CheckOptions(select=("architecture/forbidden-layer-dependency",))


def _project(
    tmp_path: Path, files: dict[str, str], config: str = LAYERED_CONFIG
) -> Path:
    base = {
        "smelt.yml": config,
        "app/__init__.py": "",
        "app/domain/__init__.py": "",
        "app/domain/user.py": "class User: ...\n",
        "app/application/__init__.py": "",
        "app/infra/__init__.py": "",
        "app/infra/db.py": "class Db: ...\n",
    }
    return write_project(tmp_path, {**base, **files})


def _excluding(path: str) -> str:
    return LAYERED_CONFIG.replace(
        "root_packages: [app]", f"root_packages: [app]\n  exclude: [{path}]"
    )


class TestExcludedTargets:
    @pytest.mark.parametrize(
        "statement",
        [
            "from app.infra.generated import Thing",
            "from app.infra import generated",
            "import app.infra.generated",
        ],
    )
    @pytest.mark.parametrize(
        ("exclude", "generated"),
        [
            pytest.param(
                "app/infra/generated/**",
                "app/infra/generated/__init__.py",
                id="package",
            ),
            pytest.param(
                "app/infra/generated.py", "app/infra/generated.py", id="single-module"
            ),
        ],
    )
    def test_excluded_target_keeps_its_layer(
        self, tmp_path: Path, exclude: str, generated: str, statement: str
    ) -> None:
        root = _project(
            tmp_path,
            {"app/domain/user.py": f"{statement}\n", generated: "class Thing: ...\n"},
            _excluding(exclude),
        )

        [found] = violations(root, ONLY_ARC001)

        assert found.message == "domain must not depend on infrastructure"
        assert found.target_module == "app.infra.generated"

    def test_excluded_target_reaches_nothing_its_parent_imports(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "app/__init__.py": "from app.infra.db import Db\n",
                "app/domain/user.py": "from app.generated import Thing\n",
                "app/generated.py": "class Thing: ...\n",
            },
            _excluding("app/generated.py") + "  import_graph: {transitive: true}\n",
        )

        assert violations(root, ONLY_ARC001) == []


class TestDirectImports:
    def test_allowed_dependency_is_clean(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {"app/application/service.py": "from app.domain.user import User\n"},
        )

        assert violations(root, ONLY_ARC001) == []

    def test_forbidden_dependency_reports_import_line(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "app/application/service.py": "import os\n\nfrom app.infra.db import Db\n"
            },
        )

        [found] = violations(root, ONLY_ARC001)

        assert (found.path, found.line, found.column, found.end_column) == (
            "app/application/service.py",
            3,
            26,
            28,
        )
        assert found.message == "application must not depend on infrastructure"
        assert found.expected == {"may_depend_on": ["domain"]}
        assert found.target_module == "app.infra.db"

    def test_relative_imports_are_resolved(self, tmp_path: Path) -> None:
        root = _project(tmp_path, {"app/domain/rules.py": "from ..infra import db\n"})

        [found] = violations(root, ONLY_ARC001)

        assert (found.layer, found.target_module) == ("domain", "app.infra.db")

    def test_imports_inside_the_same_layer_are_allowed(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path, {"app/domain/order.py": "from app.domain.user import User\n"}
        )

        assert violations(root, ONLY_ARC001) == []


class TestTypeChecking:
    source = """
        from typing import TYPE_CHECKING

        if TYPE_CHECKING:
            from app.infra.db import Db
    """

    def test_type_checking_imports_count_by_default(self, tmp_path: Path) -> None:
        root = _project(tmp_path, {"app/application/service.py": self.source})

        assert [v.line for v in violations(root, ONLY_ARC001)] == [4]

    def test_type_checking_imports_can_be_ignored(self, tmp_path: Path) -> None:
        config = LAYERED_CONFIG + "  import_graph:\n    type_checking: ignore\n"
        root = _project(tmp_path, {"app/application/service.py": self.source}, config)

        assert violations(root, ONLY_ARC001) == []


INDIRECT_FILES = {
    "app/helpers.py": "from app.infra.db import Db\n",
    "app/application/service.py": "from app import helpers\n",
}


class TestTransitive:
    def test_indirect_chain_is_ignored_by_default(self, tmp_path: Path) -> None:
        root = _project(tmp_path, INDIRECT_FILES)

        assert violations(root, ONLY_ARC001) == []

    def test_indirect_chain_reports_full_path(self, tmp_path: Path) -> None:
        config = LAYERED_CONFIG + "  import_graph:\n    transitive: true\n"
        root = _project(tmp_path, INDIRECT_FILES, config)

        [found] = violations(root, ONLY_ARC001)

        assert (
            found.message
            == "application must not depend on infrastructure (indirectly)"
        )
        assert [(link.importer, link.imported) for link in found.import_chain] == [
            ("app.application.service", "app.helpers"),
            ("app.helpers", "app.infra.db"),
        ]

    def test_allowed_layer_does_not_hide_a_forbidden_dependency(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "app/application/service.py": "from app.domain import user\n",
                "app/domain/user.py": "from app.infra import db\n",
            },
            LAYERED_CONFIG + "  import_graph: {transitive: true}\n",
        )

        found = violations(root, ONLY_ARC001)

        assert [(v.source_module, v.target_module) for v in found] == [
            ("app.application.service", "app.infra.db"),
            ("app.domain.user", "app.infra.db"),
        ]
        assert [link.line for link in found[0].import_chain] == [1, 1]

    def test_shortest_witness_is_stable_and_cycles_terminate(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "app/application/service.py": "from app import z, a, long\n",
                "app/a.py": "from app import z\n\nfrom app.infra import db\n",
                "app/z.py": "from app import a\nfrom app.infra import db\n",
                "app/long.py": "from app import a\n",
            },
            LAYERED_CONFIG + "  import_graph: {transitive: true}\n",
        )

        [found] = violations(root, ONLY_ARC001)

        assert [link.imported for link in found.import_chain] == [
            "app.a",
            "app.infra.db",
        ]
        assert [link.line for link in found.import_chain] == [1, 3]

    @pytest.mark.parametrize("guarded_hop", ["first", "middle", "last"])
    @pytest.mark.parametrize(
        ("type_checking", "expected_findings"), [("include", 1), ("ignore", 0)]
    )
    def test_type_checking_policy_applies_to_every_hop(
        self,
        tmp_path: Path,
        guarded_hop: str,
        type_checking: str,
        expected_findings: int,
    ) -> None:
        statements = {
            "first": ("app/application/service.py", "from app import helpers\n"),
            "middle": ("app/helpers.py", "from app import bridge\n"),
            "last": ("app/bridge.py", "from app.infra import db\n"),
        }
        files = dict(statements.values())
        path, statement = statements[guarded_hop]
        files[path] = (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    " + statement
        )
        root = _project(
            tmp_path,
            files,
            LAYERED_CONFIG
            + f"  import_graph: {{transitive: true, type_checking: {type_checking}}}\n",
        )

        found = violations(root, ONLY_ARC001)

        assert len(found) == expected_findings
        if found:
            assert [link.line for link in found[0].import_chain] == [
                3 if hop == guarded_hop else 1 for hop in statements
            ]

    def test_direct_violation_does_not_gain_a_duplicate_indirect_report(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                **INDIRECT_FILES,
                "app/application/service.py": "from app import helpers\nfrom app.infra import db\n",
            },
            LAYERED_CONFIG + "  import_graph: {transitive: true}\n",
        )

        [found] = violations(root, ONLY_ARC001)

        assert found.line == 2
        assert found.import_chain == ()

    def test_allowed_reachable_layers_are_clean(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "app/application/service.py": "from app import helpers\n",
                "app/helpers.py": "from app.domain import user\n",
            },
            LAYERED_CONFIG + "  import_graph: {transitive: true}\n",
        )

        assert violations(root, ONLY_ARC001) == []

    def test_long_chains_have_no_reexport_hop_limit(self, tmp_path: Path) -> None:
        bridges = [f"app.bridge{i}" for i in range(12)]
        files = {
            f"{module.replace('.', '/')}.py": f"import {target}\n"
            for module, target in zip(
                bridges, [*bridges[1:], "app.infra.db"], strict=True
            )
        }
        root = _project(
            tmp_path,
            {"app/application/service.py": "import app.bridge0\n", **files},
            LAYERED_CONFIG + "  import_graph: {transitive: true}\n",
        )

        [found] = violations(root, ONLY_ARC001)

        assert [link.imported for link in found.import_chain] == [
            *bridges,
            "app.infra.db",
        ]


def test_wiring_does_not_inherit_the_framework_of_another_layer(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                architecture:
                  import_graph: {transitive: true}
                  wiring: [app.adapters.provider]
                  layers:
                    adapters: []
                    web: []
                  root_paths:
                    adapters: adapters
                    web: web
                  third_party:
                    adapters: []
                    web: [fastapi]
            """,
            "app/__init__.py": "",
            "app/adapters/__init__.py": "",
            "app/adapters/provider.py": (
                "from app.web import router\n"
                "from app.adapters import helper\n"
                "import dishka\n"
            ),
            "app/adapters/helper.py": "import requests\n",
            "app/web/__init__.py": "",
            "app/web/router.py": "import fastapi\n",
        },
    )

    found = violations(
        root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
    )

    assert {(v.source_module, v.target_module) for v in found} == {
        ("app.adapters.provider", "dishka"),
        ("app.adapters.provider", "requests"),
        ("app.adapters.helper", "requests"),
    }


@pytest.mark.parametrize("web", ["aaa", "web"])
def test_allowed_layer_does_not_hide_a_helper_of_the_wiring_layer(
    tmp_path: Path, web: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: 5
                project: {{root_packages: [app]}}
                architecture:
                  import_graph: {{transitive: true}}
                  wiring: [app.adapters.provider]
                  layers: {{adapters: [], web: []}}
                  root_paths: {{adapters: adapters, web: {web}}}
                  third_party:
                    adapters: []
                    web: [fastapi]
            """,
            "app/__init__.py": "",
            "app/adapters/__init__.py": "",
            "app/adapters/provider.py": (
                f"from app.{web} import router\nfrom app.adapters import helper\n"
            ),
            "app/adapters/helper.py": "import fastapi\n",
            f"app/{web}/__init__.py": "",
            f"app/{web}/router.py": "import fastapi\n",
        },
    )

    found = violations(
        root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
    )

    chains = {
        v.source_module: (v.line, [link.imported for link in v.import_chain])
        for v in found
    }
    assert chains == {
        "app.adapters.provider": (2, ["app.adapters.helper", "fastapi"]),
        "app.adapters.helper": (1, []),
    }


def test_edges_group_modules_by_their_layer_assignment(tmp_path: Path) -> None:
    config = """
version: 5
project: {root_packages: [app]}
architecture:
  layers:
    values: []
    adapters: [values]
  layer_modules:
    values: [app.core]
    adapters: [app.api]
"""
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/api/routes.py": "",
            "app/core/__init__.py": "",
            "app/core/model.py": "from app.api import routes\n",
        },
    )

    [found] = violations(root, ONLY_ARC001)

    assert found.edge == "values -> adapters"


@pytest.mark.parametrize(
    ("code", "loader"),
    [
        (
            "from importlib import import_module as load\ndb = load('app.infra.db')",
            "importlib.import_module",
        ),
        (
            "import importlib as lib\ndb = lib.import_module(name='app.infra.db')",
            "importlib.import_module",
        ),
        ("def read():\n    return __import__('app.infra.db')", "__import__"),
        (
            "def read():\n    from importlib import import_module\n    return import_module('app.infra.db')",
            "importlib.import_module",
        ),
    ],
)
def test_literal_load_obeys_layer_and_package_boundaries(
    tmp_path: Path, code: str, loader: str
) -> None:
    config = (
        LAYERED_CONFIG + "  packages: {storage: {match: app.infra, public: ['.']}}\n"
    )
    root = _project(tmp_path, {"app/domain/order.py": code}, config)
    found = violations(
        root,
        CheckOptions(
            select=(
                "architecture/forbidden-layer-dependency",
                "api/forbidden-module-import",
            )
        ),
    )
    assert [(v.code, v.line, v.target_module) for v in found] == [
        ("api/forbidden-module-import", len(code.splitlines()), "app.infra.db"),
        (
            "architecture/forbidden-layer-dependency",
            len(code.splitlines()),
            "app.infra.db",
        ),
    ]
    assert [v.expected and v.expected["loader"] for v in found] == [loader, loader]


@pytest.mark.parametrize(
    "code",
    [
        "from importlib import import_module as load\nload = custom\nload('app.infra.db')",
        "from importlib import import_module as load\ndef run(load): return load('app.infra.db')",
        "def __import__(name): return name\n__import__('app.infra.db')",
        "client.import_module('app.infra.db')",
        "from importlib import import_module as load\nload('app.domain.user')",
        "def bind():\n    from importlib import import_module as load\ndef use(): return load('app.infra.db')",
    ],
)
def test_unrelated_shadowed_and_allowed_loads(tmp_path: Path, code: str) -> None:
    root = _project(tmp_path, {"app/domain/order.py": code})
    assert violations(root, ONLY_ARC001) == []


def test_unresolved_loads_are_coverage_evidence_only(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/domain/order.py": """
        from importlib import import_module as load
        load(target)
        load('.db', package='app.infra')
        load('app.infra.db', **options)
        __import__('app.infra.missing')
        __import__('app.infra.generated')
    """,
            "app/infra/generated.py": "",
        },
        _excluding("app/infra/generated.py"),
    )
    report = check(root, ONLY_ARC001).report
    assert report.violations == ()
    assert [
        (item["line"], item["loader"])
        for item in coverage_of(report)["unresolved_imports"]
    ] == [
        (2, "importlib.import_module"),
        (3, "importlib.import_module"),
        (4, "importlib.import_module"),
        (5, "__import__"),
        (6, "__import__"),
    ]


def test_literal_third_party_path_uses_one_shortest_witness(tmp_path: Path) -> None:
    config = (
        LAYERED_CONFIG + "  third_party: {}\n" + "  import_graph: {transitive: true}\n"
    )
    root = _project(
        tmp_path,
        {
            "app/domain/order.py": "import app.b\nimport app.a\n",
            "app/a.py": "from importlib import import_module\nimport_module('yaml')\n",
            "app/b.py": "__import__('yaml')\n",
        },
        config,
    )
    [found] = violations(
        root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
    )
    assert (found.line, found.target_module) == (2, "yaml")
    assert found.expected is not None
    assert found.expected["dynamic_imports"] == [
        {"importer": "app.a", "line": 2, "loader": "importlib.import_module"}
    ]


def test_guarded_literal_in_a_module_cycle(tmp_path: Path) -> None:
    config = (
        LAYERED_CONFIG + "  import_graph: {cycles: [modules], type_checking: include}\n"
    )
    root = _project(
        tmp_path,
        {
            "app/domain/order.py": "if TYPE_CHECKING:\n    __import__('app.infra.db')\n    __import__('app.domain.user')\n",
            "app/domain/user.py": "import app.domain.order\n",
        },
        config,
    )
    options = CheckOptions(
        select=("architecture/import-cycle", "architecture/forbidden-layer-dependency")
    )
    assert sorted(v.code for v in violations(root, options)) == [
        "architecture/forbidden-layer-dependency",
        "architecture/import-cycle",
    ]
    write_project(root, {"smelt.yml": config.replace("include", "ignore")})
    assert violations(root, options) == []


ONLY_ARC003 = CheckOptions(select=("architecture/forbidden-layer-dependency",))


def _third_party_project(
    tmp_path: Path, third_party: str, source: str, *, transitive: bool = False
) -> Path:
    config = f"""
version: 5
project:
  root_packages: [app]
architecture:
  import_graph: {{transitive: {str(transitive).lower()}}}
  layers: {{domain: []}}
  root_paths: {{domain: domain}}
  third_party:
    domain: {third_party}
"""
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/domain/model.py": source,
        },
    )


class TestListedLibraries:
    policy = "[pydantic, sqlalchemy.orm]"

    def test_all_aliases_of_a_squashed_external_import_are_checked(
        self, tmp_path: Path
    ) -> None:
        root = _third_party_project(
            tmp_path, "[sqlalchemy.orm]", "import sqlalchemy.orm, sqlalchemy.sql\n"
        )

        [found] = violations(root, ONLY_ARC003)

        assert found.target_module == "sqlalchemy"
        assert found.column == 1

    @pytest.mark.parametrize(
        ("source", "expected_module", "expected_name"),
        [
            pytest.param(
                "from requests import Session; from pydantic import BaseModel\n",
                "requests",
                "Session",
                id="from-import",
            ),
            pytest.param(
                "import requests; from pydantic import BaseModel\n",
                "requests",
                "requests",
                id="module-import",
            ),
            pytest.param(
                "from sqlalchemy import text; from sqlalchemy.orm import Mapped\n",
                "sqlalchemy",
                "text",
                id="same-package",
            ),
        ],
    )
    def test_imports_on_the_same_line_keep_their_own_names(
        self, tmp_path: Path, source: str, expected_module: str, expected_name: str
    ) -> None:
        root = _third_party_project(tmp_path, self.policy, source)

        [found] = violations(root, ONLY_ARC003)

        assert found.target_module == expected_module
        assert found.column == source.index(expected_name) + 1

    def test_repeated_imports_on_the_same_line_count_individually(
        self, tmp_path: Path
    ) -> None:
        root = _third_party_project(
            tmp_path,
            self.policy,
            "from requests import Session; from requests import get\n",
        )

        found = violations(root, ONLY_ARC003)

        assert len(found) == 2
        assert found[0].column != found[1].column

    def test_allowed_package_and_submodules(self, tmp_path: Path) -> None:
        root = _third_party_project(
            tmp_path,
            self.policy,
            "import pydantic.fields\nfrom sqlalchemy.orm import Mapped\n",
        )

        assert violations(root, ONLY_ARC003) == []

    def test_standard_library_is_never_third_party(self, tmp_path: Path) -> None:
        root = _third_party_project(
            tmp_path,
            self.policy,
            "from __future__ import annotations\nimport os\nimport json.decoder\n",
        )

        assert violations(root, ONLY_ARC003) == []

    def test_other_package_lists_what_is_allowed(self, tmp_path: Path) -> None:
        root = _third_party_project(tmp_path, self.policy, "import requests\n")

        [found] = violations(root, ONLY_ARC003)

        assert (
            found.message
            == "domain must not import requests (domain allows only: pydantic, sqlalchemy.orm)"
        )

    def test_parent_of_allowed_submodule_is_denied(self, tmp_path: Path) -> None:
        root = _third_party_project(
            tmp_path, self.policy, "from sqlalchemy import text\n"
        )

        assert [v.code for v in violations(root, ONLY_ARC003)] == [
            "architecture/forbidden-layer-dependency"
        ]

    def test_an_empty_list_allows_nothing(self, tmp_path: Path) -> None:
        root = _third_party_project(tmp_path, "[]", "import attrs\n")

        [found] = violations(root, ONLY_ARC003)

        assert (
            found.message
            == "domain must not import attrs (domain allows no third-party packages)"
        )


STACKED_LAYERS = """
version: 5
project: {root_packages: [app]}
architecture:
  layer_root: app
  layers:
    kernel: []
    hooks: [kernel]
    runtime: [hooks]
  third_party:
    kernel: [httpx]
  import_graph: {transitive: true}
"""
STACKED_FILES = {
    "app/__init__.py": "",
    "app/kernel.py": "import httpx\n",
    "app/hooks.py": "from app.kernel import httpx\n",
    "app/runtime.py": "",
}
INHERITED = "  layer_access: inherited\n"


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        pytest.param(
            "from app import kernel", "runtime must not depend on kernel", id="direct"
        ),
        pytest.param(
            "from app import hooks",
            "runtime must not depend on kernel (indirectly)",
            id="transitive",
        ),
    ],
)
def test_layer_access_decides_whether_permissions_are_inherited(
    tmp_path: Path, statement: str, message: str
) -> None:
    files = {**STACKED_FILES, "app/runtime.py": f"{statement}\n"}
    root = write_project(tmp_path, {**files, "smelt.yml": STACKED_LAYERS})
    [exact] = violations(root, ONLY_ARC001)
    write_project(root, {"smelt.yml": STACKED_LAYERS + INHERITED})

    assert exact.message == message
    assert violations(root, ONLY_ARC001) == []


def test_inherited_access_keeps_reverse_imports_and_libraries_closed(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            **STACKED_FILES,
            "smelt.yml": STACKED_LAYERS + INHERITED,
            "app/kernel.py": "from app import runtime\n",
            "app/hooks.py": "",
            "app/runtime.py": "import httpx\n",
        },
    )

    found = violations(root, ONLY_ARC001)

    assert [(violation.path, violation.message) for violation in found] == [
        ("app/kernel.py", "kernel must not depend on runtime"),
        (
            "app/runtime.py",
            "runtime must not import httpx (runtime allows no third-party packages)",
        ),
    ]


def test_a_refused_import_lists_the_inherited_layers(tmp_path: Path) -> None:
    layers = STACKED_LAYERS.replace("runtime: [hooks]", "runtime: [hooks]\n    api: []")
    root = write_project(
        tmp_path,
        {
            **STACKED_FILES,
            "smelt.yml": layers + INHERITED,
            "app/api.py": "",
            "app/runtime.py": "from app import api\n",
        },
    )

    [found] = violations(root, ONLY_ARC001)

    assert found.expected == {"may_depend_on": ["hooks", "kernel"]}


def test_a_layer_open_to_any_library_reports_nothing(tmp_path: Path) -> None:
    root = _third_party_project(tmp_path, "any", "import fastapi\nimport httpx\n")

    assert violations(root, ONLY_ARC003) == []


class TestTransitiveExternalDependencies:
    @pytest.mark.parametrize("transitive", [False, True])
    def test_framework_import_through_shared_code(
        self, tmp_path: Path, transitive: bool
    ) -> None:
        root = _third_party_project(
            tmp_path,
            "[pydantic]",
            "\nfrom app.shared import utils\n",
            transitive=transitive,
        )
        write_project(
            root,
            {
                "app/shared/utils.py": "import os\n\nfrom sqlalchemy.orm import Session\n",
            },
        )

        found = violations(root, ONLY_ARC003)

        assert len(found) == int(transitive)
        if found:
            violation = found[0]
            assert (violation.path, violation.line, violation.target_module) == (
                "app/domain/model.py",
                1,
                "sqlalchemy",
            )
            assert violation.edge == "domain -> sqlalchemy"
            assert [link.to_json() for link in violation.import_chain] == [
                {
                    "importer": "app.domain.model",
                    "imported": "app.shared.utils",
                    "line": 1,
                },
                {"importer": "app.shared.utils", "imported": "sqlalchemy", "line": 3},
            ]
            assert "indirectly" in violation.message
            assert violation.expected == {"third_party": ["pydantic"]}

    @pytest.mark.parametrize(
        "statement",
        [
            "from sqlalchemy.orm import Session\nfrom sqlalchemy.sql import text\n",
            "import sqlalchemy.orm, sqlalchemy.sql\n",
        ],
    )
    def test_external_submodule_policy_checks_every_reachable_statement(
        self, tmp_path: Path, statement: str
    ) -> None:
        root = _third_party_project(
            tmp_path,
            "[sqlalchemy.orm]",
            "from app import bridge\n",
            transitive=True,
        )
        write_project(root, {"app/bridge.py": statement})

        [found] = violations(root, ONLY_ARC003)

        assert found.target_module == "sqlalchemy"
        assert found.import_chain[-1].importer == "app.bridge"

    def test_allowed_submodule_does_not_hide_denied_import_on_another_route(
        self, tmp_path: Path
    ) -> None:
        root = _third_party_project(
            tmp_path,
            "[sqlalchemy.orm]",
            "from sqlalchemy.orm import Session\nfrom app import a, b\n",
            transitive=True,
        )
        write_project(
            root,
            {
                "app/a.py": "from sqlalchemy.orm import Session\n",
                "app/b.py": "from sqlalchemy.sql import text\n",
            },
        )

        [found] = violations(root, ONLY_ARC003)

        assert [link.imported for link in found.import_chain] == ["app.b", "sqlalchemy"]

    def test_allowed_dependencies_and_stdlib_remain_clean(self, tmp_path: Path) -> None:
        root = _third_party_project(
            tmp_path,
            "[sqlalchemy.orm]",
            "from app import bridge\n",
            transitive=True,
        )
        write_project(
            root, {"app/bridge.py": "import os\nfrom sqlalchemy.orm import Session\n"}
        )

        assert violations(root, ONLY_ARC003) == []

    def test_one_shortest_report_per_denied_package(self, tmp_path: Path) -> None:
        root = _third_party_project(
            tmp_path, "[]", "from app import a, b\n", transitive=True
        )
        write_project(
            root,
            {
                "app/a.py": "import requests\nfrom requests import get\n",
                "app/b.py": "from requests import Session\n",
            },
        )

        [found] = violations(root, ONLY_ARC003)

        assert [link.imported for link in found.import_chain] == ["app.a", "requests"]

    @pytest.mark.parametrize("guarded_hop", ["first", "last"])
    @pytest.mark.parametrize("type_checking", ["include", "ignore"])
    def test_type_checking_imports_cannot_bridge_an_ignored_chain(
        self, tmp_path: Path, guarded_hop: str, type_checking: str
    ) -> None:
        root = _third_party_project(
            tmp_path, "[]", "from app import bridge\n", transitive=True
        )
        write_project(root, {"app/bridge.py": "import requests\n"})
        config_path = root / "smelt.yml"
        config_path.write_text(
            config_path.read_text(encoding="utf-8").replace(
                "transitive: true", f"transitive: true, type_checking: {type_checking}"
            ),
            encoding="utf-8",
        )
        path = root / (
            "app/domain/model.py" if guarded_hop == "first" else "app/bridge.py"
        )
        path.write_text(
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    "
            + path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

        assert len(violations(root, ONLY_ARC003)) == int(type_checking == "include")


_DENYING = """
version: 5
project: {root_packages: [app]}
architecture:
  third_party: {}
  layers:
    core: []
  layer_modules:
    core: [app]
"""


@pytest.mark.parametrize(
    ("path", "statement", "written"),
    [
        ("app/main.py", "from ..other import thing", "..other"),
        ("app/main.py", "from ..other import (\n    first,\n    second,\n)", "..other"),
        ("app/main.py", "from .. import other", ".."),
        ("app/__init__.py", "from ..other import thing", "..other"),
        ("app/main.py", "from ...other import thing", "...other"),
        ("app/main.py", "from ... import other", "..."),
        ("app/api/routes.py", "from ....other import thing", "....other"),
    ],
)
def test_an_import_beyond_the_top_level_package_is_named_as_written(
    tmp_path: Path, path: str, statement: str, written: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _DENYING,
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            path: statement,
        },
    )

    [found] = violations(root, ONLY_ARC001)

    assert found.message == (
        f"core must not import from {written} (it leaves the top-level package app)"
    )
    assert found.target_module == written
    assert found.edge == f"core -> {written}"
    assert found.expected == {"top_level_package": "app"}
    assert found.hint is not None
    assert "third_party" not in found.hint


def test_a_shared_base_closes_every_layer_that_lists_nothing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": "architecture: {third_party: {everywhere: [pydantic]}}\n",
            "smelt.yml": """
            version: 5
            extends: [base.yml]
            project: {root_packages: [app]}
            architecture:
              layers:
                outer: []
                inner: []
              layer_modules:
                outer: [app.client]
                inner: [app.domain]
              third_party:
                outer: [requests]
            """,
            "app/__init__.py": "",
            "app/client.py": "import pydantic\nimport requests\n",
            "app/domain.py": "import pydantic\nimport requests\n",
        },
    )

    [found] = violations(root, ONLY_ARC001)

    assert found.message == (
        "inner must not import requests (inner allows only: pydantic)"
    )
    assert found.expected == {"third_party": ["pydantic"]}
    assert found.hint == (
        "Keep requests in a layer that allows it (outer) and let inner depend on an "
        "abstraction."
    )


def test_relative_and_third_party_imports_beside_it_keep_their_result(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _DENYING,
            "app/__init__.py": "",
            "app/other.py": "thing = 1\n",
            "app/main.py": "import requests\n\nfrom .other import thing\n",
        },
    )

    [found] = violations(root, ONLY_ARC001)

    assert (found.line, found.message) == (
        1,
        "core must not import requests (core allows no third-party packages)",
    )
    assert found.hint == (
        "No layer may import requests. List it in architecture.third_party for core, "
        "or for the one module that should use it."
    )


def test_an_indirect_import_beyond_the_top_level_package_names_its_module(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              import_graph: {transitive: true}
              layers:
                core: []
              layer_modules:
                core: [app.core]
              third_party: {}
            """,
            "app/__init__.py": "",
            "app/core.py": "from app import db\n",
            "app/db.py": "from ..other import thing\n",
        },
    )

    [found] = violations(root, ONLY_ARC001)

    assert (found.path, found.message) == (
        "app/core.py",
        "core must not import from ..other (it leaves the top-level package app) "
        "(indirectly)",
    )
    assert [link.imported for link in found.import_chain] == ["app.db", "..other"]
    assert found.hint is not None
    assert "app.db" in found.hint


CENTRAL_EVENTS = """
version: 5
project: {root_packages: [app]}
architecture:
  features: app.features
  layers:
    service: [events]
    events: []
"""


def _events_project(tmp_path: Path, config: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/events/__init__.py": "",
            "app/events/bus.py": "from app.features.chat.service import NAME\n",
            "app/features/__init__.py": "",
            "app/features/chat/__init__.py": "",
            "app/features/chat/service.py": "NAME = 1\n",
            "app/features/chat/events.py": (
                "from app.features.chat.service import NAME\n"
            ),
        },
    )


def test_a_layer_kept_out_of_features_still_covers_its_central_package(
    tmp_path: Path,
) -> None:
    root = _events_project(tmp_path, CENTRAL_EVENTS)
    by_name = [found.path for found in violations(root, ONLY_ARC001)]
    config = CENTRAL_EVENTS + "  feature_paths: {events: null}\n"
    (root / "smelt.yml").write_text(config, encoding="utf-8")

    assert by_name == ["app/events/bus.py", "app/features/chat/events.py"]
    assert [found.path for found in violations(root, ONLY_ARC001)] == [
        "app/events/bus.py"
    ]


def test_a_file_no_layer_claims_names_only_the_layers_of_features(
    tmp_path: Path,
) -> None:
    config = CENTRAL_EVENTS + "  feature_paths: {events: null}\n"
    root = _events_project(tmp_path, config)

    [found] = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

    assert found.path == "app/features/chat/events.py"
    assert found.message == (
        "chat contains module events.py, which is in no layer (service)"
    )
