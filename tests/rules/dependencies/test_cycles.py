from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

ONLY_ARC004 = CheckOptions(select=("architecture/import-cycle",))


def test_aggregated_sibling_cycle_does_not_invent_a_concrete_cycle(
    tmp_path: Path,
) -> None:
    config = "version: 5\nproject: {root_packages: [app]}\narchitecture: {import_graph: {cycles: [siblings]}}\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/left/__init__.py": "",
            "app/right/__init__.py": "",
            "app/left/consumer.py": "from app.right.contract import Item\n",
            "app/right/consumer.py": "from app.left.contract import Item\n",
            "app/left/contract.py": "class Item: pass\n",
            "app/right/contract.py": "class Item: pass\n",
        },
    )
    [aggregate] = violations(tmp_path, ONLY_ARC004)
    assert aggregate.expected is not None
    assert aggregate.expected["graph_kind"] == "aggregated"
    write_project(tmp_path, {"smelt.yml": config.replace("[siblings]", "[modules]")})
    assert violations(tmp_path, ONLY_ARC004) == []


@pytest.mark.parametrize("annotation_policy", ["include", "ignore"])
def test_concrete_annotation_cycles_have_separate_selection_and_phase_witnesses(
    tmp_path: Path, annotation_policy: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{root_packages: [app]}}\narchitecture: {{import_graph: {{cycles: [modules], type_checking_cycles: {annotation_policy}}}}}\n",
            "app/__init__.py": "",
            "app/a.py": "from app import b\n",
            "app/b.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app import a\n",
        },
    )
    found = violations(tmp_path, ONLY_ARC004)
    assert len(found) == int(annotation_policy == "include")
    if found:
        expected = found[0].expected
        assert expected is not None
        assert expected["graph_kind"] == "concrete-modules"
        assert [edge["phase"] for edge in expected["witness_edges"]] == [
            "runtime",
            "type-checking",
        ]


def test_runtime_witness_is_preferred_over_a_shorter_annotation_cycle(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture: {import_graph: {cycles: [modules]}}\n",
            "app/__init__.py": "",
            "app/a.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app import b\n",
            "app/b.py": "from app import a, c\n",
            "app/c.py": "from app import d\n",
            "app/d.py": "from app import b\n",
        },
    )
    [finding] = violations(tmp_path, ONLY_ARC004)
    assert "type checking only" not in finding.message
    assert finding.expected is not None
    assert finding.expected["cycle"] == ["app.b", "app.c", "app.d", "app.b"]
    assert {edge["phase"] for edge in finding.expected["witness_edges"]} == {"runtime"}


def test_excluding_annotation_cycles_keeps_annotation_layer_checks(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture:\n  layers: {domain: [], infra: []}\n  root_paths: {domain: domain, infra: infra}\n  import_graph: {cycles: [modules], type_checking: include, type_checking_cycles: ignore}\n",
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/infra/__init__.py": "",
            "app/domain/model.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.infra import adapter\n",
            "app/infra/adapter.py": "",
        },
    )
    assert [
        finding.code
        for finding in violations(
            tmp_path,
            CheckOptions(
                select=(
                    "architecture/forbidden-layer-dependency",
                    "architecture/import-cycle",
                )
            ),
        )
    ] == ["architecture/forbidden-layer-dependency"]


class TestExcludedModules:
    @pytest.mark.parametrize(
        "statement",
        [
            "from .generated import Thing",
            "from app.generated import Thing",
            "from .generated.types import Thing",
            "from . import generated",
            "from app import generated",
            "import app.generated",
        ],
    )
    @pytest.mark.parametrize(
        ("exclude", "generated"),
        [
            pytest.param(
                "app/generated/**",
                ["app/generated/__init__.py", "app/generated/types.py"],
                id="package-contents",
            ),
            pytest.param(
                "app/generated",
                ["app/generated/__init__.py", "app/generated/types.py"],
                id="package-directory",
            ),
            pytest.param(
                "app/generated/**", ["app/generated/types.py"], id="namespace-package"
            ),
            pytest.param("app/generated.py", ["app/generated.py"], id="single-module"),
        ],
    )
    def test_import_of_excluded_code_is_no_import_of_its_parent(
        self, tmp_path: Path, exclude: str, generated: list[str], statement: str
    ) -> None:
        root = self._project(tmp_path, exclude=exclude, statement=statement)
        write_project(root, dict.fromkeys(generated, "class Thing: ...\n"))

        assert violations(root, ONLY_ARC004) == []

    @pytest.mark.parametrize(
        "statement", ["from app import VERSION", "from . import generated, VERSION"]
    )
    def test_attribute_import_still_resolves_to_the_package(
        self, tmp_path: Path, statement: str
    ) -> None:
        root = self._project(tmp_path, exclude="app/generated/**", statement=statement)
        write_project(root, {"app/generated/__init__.py": ""})

        [found] = violations(root, ONLY_ARC004)

        assert found.edge == "app -> app.client -> app"

    def test_analyzed_module_below_an_excluded_initializer_keeps_its_edges(
        self, tmp_path: Path
    ) -> None:
        root = self._project(
            tmp_path,
            exclude="app/generated/__init__.py",
            statement="from .generated.types import Thing",
        )
        write_project(
            root,
            {
                "app/generated/__init__.py": "",
                "app/generated/types.py": "import app.client\nclass Thing: ...\n",
            },
        )

        [found] = violations(root, ONLY_ARC004)

        assert found.edge == "app.client -> app.generated.types -> app.client"

    @staticmethod
    def _project(tmp_path: Path, *, exclude: str, statement: str) -> Path:
        return write_project(
            tmp_path,
            {
                "smelt.yml": f"""
                    version: 5
                    project:
                      root_packages: [app]
                      exclude: [{exclude}]
                    architecture:
                      import_graph: {{cycles: [modules]}}
                    """,
                "app/__init__.py": "from .client import Client\nVERSION = 1\n",
                "app/client.py": f"{statement}\nclass Client: ...\n",
            },
        )


class TestSiblingCycles:
    def test_reports_shortest_cycle_once(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "",
                "app/a.py": "from app import b\n",
                "app/b.py": "from app import c\n",
                "app/c.py": "from app import a\n",
            },
        )

        [found] = violations(root, ONLY_ARC004)

        assert found.message == "import cycle between modules in app: a -> b -> c -> a"
        assert found.edge == "a -> b -> c -> a"
        assert [link.line for link in found.import_chain] == [1, 1, 1]
        assert found.path == "app/a.py"

    def test_witness_joins_the_hops_inside_a_package(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "",
                "app/features/__init__.py": "",
                "app/features/admin.py": "from app.platform.auth import ERRORS\n",
                "app/features/auth.py": "",
                "app/platform/__init__.py": "",
                "app/platform/auth/__init__.py": "from .guard import ERRORS\n",
                "app/platform/auth/guard.py": (
                    "from app.features import auth\nERRORS = ()\n"
                ),
            },
        )

        [found] = violations(root, ONLY_ARC004)

        assert found.edge == "features -> platform -> features"
        assert [(link.importer, link.imported) for link in found.import_chain] == [
            ("app.features.admin", "app.platform.auth"),
            ("app.platform.auth", "app.platform.auth.guard"),
            ("app.platform.auth.guard", "app.features.auth"),
        ]

    def test_cycle_through_type_checking_import_is_marked(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "",
                "app/a.py": "from app import b\n",
                "app/b.py": (
                    "from typing import TYPE_CHECKING\n"
                    "if TYPE_CHECKING:\n"
                    "    from app import a\n"
                ),
            },
        )

        [found] = violations(root, ONLY_ARC004)

        assert found.message == (
            "import cycle between modules in app: a -> b -> a (type checking only)"
        )
        assert found.expected == {
            "cycle": ["a", "b", "a"],
            "members": ["a", "b"],
            "cyclic_edges": ["modules in app:a -> b", "modules in app:b -> a"],
            "type_checking_only": ["b -> a"],
            "graph_kind": "aggregated",
            "witness_edges": [
                {
                    "importer": "app.a",
                    "imported": "app.b",
                    "line": 1,
                    "phase": "runtime",
                },
                {
                    "importer": "app.b",
                    "imported": "app.a",
                    "line": 3,
                    "phase": "type-checking",
                },
            ],
        }
        assert found.hint is not None
        assert found.hint.startswith(
            "Only type checkers see this cycle: b -> a is imported under "
            "`if TYPE_CHECKING:`"
        )

    def test_runtime_import_beside_a_guarded_one_is_a_runtime_cycle(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "",
                "app/a.py": "from app import b\n",
                "app/b.py": (
                    "from typing import TYPE_CHECKING\n"
                    "if TYPE_CHECKING:\n"
                    "    from app import a\n"
                    "def load():\n"
                    "    from app.a import thing\n"
                ),
            },
        )

        [found] = violations(root, ONLY_ARC004)

        assert found.message == "import cycle between modules in app: a -> b -> a"
        assert found.expected == {
            "cycle": ["a", "b", "a"],
            "members": ["a", "b"],
            "cyclic_edges": ["modules in app:a -> b", "modules in app:b -> a"],
            "graph_kind": "aggregated",
            "witness_edges": [
                {
                    "importer": "app.a",
                    "imported": "app.b",
                    "line": 1,
                    "phase": "runtime",
                },
                {
                    "importer": "app.b",
                    "imported": "app.a",
                    "line": 3,
                    "phase": "type-checking",
                },
            ],
        }

    def test_import_of_parent_package_is_not_a_cycle(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "from app.sub import thing\n",
                "app/sub/__init__.py": "",
                "app/sub/thing.py": "import app\n",
            },
        )

        assert violations(root, ONLY_ARC004) == []

    def test_scope_can_be_disabled(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": (
                    "version: 5\nproject:\n  root_packages: [app]\n"
                    "architecture:\n  import_graph:\n    cycles: [features]\n"
                ),
                "app/__init__.py": "",
                "app/a.py": "from app import b\n",
                "app/b.py": "from app import a\n",
            },
        )

        assert violations(root, ONLY_ARC004) == []


class TestLayerCycles:
    def test_only_cycles_of_allowed_dependencies_are_reported(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """
                    version: 5
                    project:
                      root_packages: [app]
                    architecture:
                      layers:
                        a: [b]
                        b: [a]
                        c: []
                      root_paths:
                        a: a
                        b: b
                        c: c
                """,
                "app/__init__.py": "",
                "app/a/__init__.py": "from app.b import x\n",
                "app/b/__init__.py": "",
                "app/b/x.py": "import app.a\n",
                "app/c/__init__.py": "import app.a\n",
            },
        )

        [found] = violations(root, ONLY_ARC004)

        assert found.message == "import cycle between layers: a -> b -> a"


class TestFeatureCycles:
    def test_wiring_import_does_not_create_feature_cycle(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """
                    version: 5
                    project: {root_packages: [app]}
                    architecture:
                      features: {root: app.features}
                      wiring: [app.features.b.infrastructure.di]
                      layers:
                        application: []
                        infrastructure: []
                      feature_paths:
                        application: application
                        infrastructure: infrastructure
                      cross_feature:
                        allow: ["application -> application"]
                """,
                "app/__init__.py": "",
                "app/features/a/application/use_case.py": (
                    "from app.features.b.application import port\n"
                ),
                "app/features/b/application/port.py": "",
                "app/features/b/infrastructure/di.py": (
                    "from app.features.a.application import use_case\n"
                ),
            },
        )

        assert violations(root, ONLY_ARC004) == []


class TestDeclaredScopes:
    @pytest.mark.parametrize(
        ("config", "expected"),
        [
            pytest.param(
                "architecture: {import_graph: {cycles: [modules]}}\n",
                ["architecture/import-cycle"],
                id="scopes-alone",
            ),
            pytest.param(
                "architecture: {import_graph: {cycles: [modules]}}\n"
                "rules: {architecture/import-cycle: off}\n",
                [],
                id="rule-off",
            ),
            pytest.param(
                "architecture: {import_graph: {cycles: []}}\n", [], id="no-scope"
            ),
            pytest.param(
                "architecture: {import_graph: {type_checking: ignore}}\n",
                [],
                id="other-setting",
            ),
        ],
    )
    def test_scopes_enable_the_check_unless_the_rule_is_off(
        self, tmp_path: Path, config: str, expected: list[str]
    ) -> None:
        root = self._project(tmp_path, config)

        assert [finding.code for finding in violations(root)] == expected

    @pytest.mark.parametrize(
        ("own", "count"),
        [
            pytest.param("", 1, id="inherited"),
            pytest.param(
                "architecture: {import_graph: {cycles: []}}\n", 0, id="cleared"
            ),
            pytest.param("rules: {architecture/import-cycle: off}\n", 0, id="off"),
        ],
    )
    def test_inherited_scopes_enable_the_check(
        self, tmp_path: Path, own: str, count: int
    ) -> None:
        root = self._project(tmp_path, f"extends: [base.yml]\n{own}")
        write_project(
            root,
            {"base.yml": "architecture: {import_graph: {cycles: [modules]}}\n"},
        )

        assert len(violations(root)) == count

    def test_root_scopes_cover_members_except_one_that_opts_out(
        self, tmp_path: Path
    ) -> None:
        sources = {
            f"packages/{name}/src/{name}/{file}.py": content
            for name in ("api", "core")
            for file, content in (
                ("__init__", ""),
                ("a", f"from {name} import b\n"),
                ("b", f"from {name} import a\n"),
            )
        }
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 6\nproject: {workspace: uv}\n"
                "architecture: {import_graph: {cycles: [modules]}}\n",
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["packages/*"]\n',
                "packages/api/pyproject.toml": '[project]\nname = "api"\n',
                "packages/core/pyproject.toml": '[project]\nname = "core"\n',
                "packages/core/smelt.yml": "rules:\n"
                "  architecture/import-cycle: {state: off, reason: Legacy plugins.}\n",
                **sources,
            },
        )

        [finding] = violations(root)
        assert (finding.code, finding.member) == (
            "architecture/import-cycle",
            "packages/api",
        )

    @staticmethod
    def _project(tmp_path: Path, config: str) -> Path:
        return write_project(
            tmp_path,
            {
                "smelt.yml": f"version: 6\nproject: {{root_packages: [app]}}\n{config}",
                "app/__init__.py": "",
                "app/a.py": "from app import b\n",
                "app/b.py": "from app import a\n",
            },
        )


UNUSED = "meta/unused-suppression"
ACCEPTED = "# smelt: ignore[architecture/import-cycle] -- accepted"
MODULES = """version: 5
project: {root_packages: [app]}
architecture: {import_graph: {cycles: [modules]}}
rules: {architecture/import-cycle: on, meta/unused-suppression: on}
"""
TWO_CYCLES = {
    "smelt.yml": MODULES,
    "app/__init__.py": "",
    "app/a.py": "from app import b\n",
    "app/b.py": "from app import a, c\n",
    "app/c.py": "from app import d\n",
    "app/d.py": "from app import b\n",
}


class TestAcceptedImports:
    @pytest.mark.parametrize(
        "select",
        [
            pytest.param((), id="all-rules"),
            pytest.param(("architecture/import-cycle",), id="cycles"),
            pytest.param((UNUSED,), id="unused-suppressions"),
        ],
    )
    def test_accepts_a_cycle_at_the_import_that_closes_it(
        self, tmp_path: Path, select: tuple[str, ...]
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": MODULES,
                "app/__init__.py": "",
                "app/a/__init__.py": "from app.a.x import X\n",
                "app/a/x.py": (
                    "from typing import TYPE_CHECKING\n"
                    "if TYPE_CHECKING:\n"
                    f"    from app.b import Y  {ACCEPTED}\n"
                    "class X: ...\n"
                ),
                "app/b/__init__.py": "from app.b.y import Y\n",
                "app/b/y.py": "from app.a import X\nclass Y: ...\n",
            },
        )

        report = check(root, CheckOptions(select=select)).report

        assert list(report.violations) == []
        assert report.suppressed == 1

    @pytest.mark.parametrize(
        ("path", "source", "remaining"),
        [
            pytest.param(
                "app/a.py",
                f"from app import b  {ACCEPTED}\n",
                "app.b -> app.c -> app.d -> app.b",
                id="first-cycle",
            ),
            pytest.param(
                "app/b.py",
                f"from app import (\n    a,  {ACCEPTED}\n    c,\n)\n",
                "app.b -> app.c -> app.d -> app.b",
                id="one-name",
            ),
            pytest.param(
                "app/c.py",
                f"{ACCEPTED}\nfrom app import d\n",
                "app.a -> app.b -> app.a",
                id="second-cycle",
            ),
        ],
    )
    def test_still_reports_the_cycles_without_the_accepted_import(
        self, tmp_path: Path, path: str, source: str, remaining: str
    ) -> None:
        root = write_project(tmp_path, {**TWO_CYCLES, path: source})

        [found] = violations(root)

        assert found.edge == remaining
        assert found.expected is not None
        assert len(found.expected["cyclic_edges"]) == remaining.count("->")

    def test_every_comment_on_one_cycle_is_used(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": MODULES,
                "app/__init__.py": "",
                "app/a.py": f"from app import b  {ACCEPTED}\n",
                "app/b.py": f"from app import a  {ACCEPTED}\n",
            },
        )

        assert violations(root) == []

    def test_comment_outside_every_cycle_is_unused(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                **TWO_CYCLES,
                "app/a.py": f"from app import b\nfrom app import e  {ACCEPTED}\n",
                "app/e.py": "",
            },
        )

        assert codes_at(violations(root)) == [
            ("architecture/import-cycle", "app/a.py", 1),
            (UNUSED, "app/a.py", 2),
        ]

    def test_comment_without_a_reason_accepts_nothing(self, tmp_path: Path) -> None:
        source = "from app import b  # smelt: ignore[architecture/import-cycle]\n"
        root = write_project(tmp_path, {**TWO_CYCLES, "app/a.py": source})

        [found] = violations(root, ONLY_ARC004)

        assert found.path == "app/a.py"

    def test_edge_between_packages_needs_a_comment_on_each_import(
        self, tmp_path: Path
    ) -> None:
        accepted = f"from app.right import item  {ACCEPTED}\n"
        root = write_project(
            tmp_path,
            {
                "smelt.yml": MODULES.replace("[modules]", "[siblings]"),
                "app/__init__.py": "",
                "app/left/__init__.py": "",
                "app/left/one.py": accepted,
                "app/left/two.py": "from app.right import item\n",
                "app/left/three.py": "",
                "app/right/__init__.py": "",
                "app/right/item.py": "from app.left import three\n",
            },
        )

        assert codes_at(violations(root)) == [
            ("architecture/import-cycle", "app/left/two.py", 1)
        ]
        write_project(root, {"app/left/two.py": accepted})
        assert violations(root) == []

    def test_yaml_entry_accepts_the_imports_of_its_files(self, tmp_path: Path) -> None:
        entry = (
            "ignore:\n"
            "  - {rule: architecture/import-cycle, paths: [app/d.py], reason: Accepted.}\n"
        )
        root = write_project(tmp_path, {**TWO_CYCLES, "smelt.yml": MODULES + entry})

        report = check(root).report

        [found] = report.violations
        assert found.edge == "app.a -> app.b -> app.a"
        assert report.ignored == 1

    def test_comment_counts_where_the_rule_is_off(self, tmp_path: Path) -> None:
        override = "overrides:\n  off: {match: app.package, rules: {architecture/import-cycle: off}}\n"
        root = write_project(
            tmp_path,
            {
                **TWO_CYCLES,
                "smelt.yml": MODULES + override,
                "app/c.py": "from app import package\n",
                "app/package/__init__.py": f"from app import b  {ACCEPTED}\n",
            },
        )

        [found] = violations(root)

        assert found.edge == "app.a -> app.b -> app.a"
