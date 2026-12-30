from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.briefing import build_briefing
from smelt.engine.check import CheckOptions
from smelt.engine.targets import resolve_target
from tests.helpers import (
    MEMBER_ARCHITECTURES,
    check,
    coverage_of,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """
version: 5
project:
  root_packages: [gw]
architecture:
  features:
    root: gw.features
  shared: [gw.shared]
  layers:
    domain: []
    application: [domain]
  feature_paths:
    domain: domain
    application: application
  cross_feature:
    allow: ["application -> application"]
"""


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    base = {
        "smelt.yml": CONFIG,
        "gw/__init__.py": "",
        "gw/shared/__init__.py": "",
        "gw/features/__init__.py": "",
        "gw/features/voice/__init__.py": "",
        "gw/features/voice/domain/__init__.py": "",
        "gw/features/voice/domain/call.py": "",
        "gw/features/voice/application/__init__.py": "",
        "gw/features/voice/application/calls.py": "",
        "gw/features/billing/__init__.py": "",
        "gw/features/billing/domain/__init__.py": "",
        "gw/features/billing/application/__init__.py": "",
    }
    return write_project(tmp_path, {**base, **files})


class TestCrossFeatureImport:
    def test_named_reexport_does_not_hide_a_foreign_feature(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "gw/__init__.py": "from gw.features.voice.application.calls import Calls\n",
                "gw/features/voice/application/calls.py": "class Calls: pass\n",
                "gw/features/billing/domain/model.py": "from gw import Calls\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert found.source_module == "gw.features.billing.domain.model"
        assert found.target_module == "gw.features.voice.application.calls"
        assert found.edge == "billing.domain -> voice.application"
        assert [link.imported for link in found.import_chain] == [
            "gw",
            "gw.features.voice.application.calls",
        ]

    def test_transitive_module_policy_includes_other_facade_dependencies(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "gw/__init__.py": "from gw.features.voice.application.calls import Calls\nfrom gw.features.voice.domain.call import Call\n",
                "gw/features/voice/application/calls.py": "class Calls: pass\n",
                "gw/features/voice/domain/call.py": "class Call: pass\n",
                "gw/features/billing/application/model.py": "from gw import Calls\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert found.source_module == "gw.features.billing.application.model"
        assert found.target_module == "gw.features.voice.domain.call"

    def test_helpers_do_not_hide_foreign_features(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "gw/features/billing/domain/model.py": "from gw.shared import bridge\n",
                "gw/shared/bridge.py": "from gw import helper\n",
                "gw/helper.py": "from gw.features.voice.domain import call\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert [link.imported for link in found.import_chain] == [
            "gw.shared.bridge",
            "gw.helper",
            "gw.features.voice.domain.call",
        ]
        assert found.edge == "billing.domain -> voice.domain"

    def test_allowed_cross_feature_dependencies_remain_clean(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "gw/features/billing/application/model.py": "from gw import helper\n",
                "gw/helper.py": "from gw.features.voice.application import calls\n",
            },
        )

        assert (
            violations(
                root, CheckOptions(select=("architecture/cross-feature-import",))
            )
            == []
        )

    def test_allowed_layer_pair(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "gw/features/billing/application/invoices.py": "from gw.features.voice.application import calls\n"
            },
        )

        assert (
            violations(
                root, CheckOptions(select=("architecture/cross-feature-import",))
            )
            == []
        )

    def test_disallowed_layer_pair(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "gw/features/billing/application/invoices.py": "from gw.features.voice.domain import call\n"
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert (
            found.message
            == "feature billing must not import feature voice (application -> domain)"
        )
        assert found.expected == {"cross_feature_allow": ["application -> application"]}
        assert found.edge == "billing.application -> voice.domain"
        assert found.hint is not None
        assert found.hint.endswith(
            "If billing may rely on voice, that is a policy decision rather than a "
            "bug: allow it under architecture.cross_feature.allow as "
            "{from: billing.application, to: voice.domain}."
        )

    def test_a_finding_lists_only_the_allowances_of_the_importing_feature(
        self, tmp_path: Path
    ) -> None:
        allow = (
            "    allow:\n"
            '      - "application -> application"\n'
            "      - {from: billing.application, to: voice.application}\n"
            "      - {from: voice.domain, to: billing.domain}\n"
        )
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    '    allow: ["application -> application"]\n', allow
                ),
                "gw/features/billing/application/invoices.py": "from gw.features.voice.domain import call\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert found.expected == {
            "cross_feature_allow": [
                "application -> application",
                "billing.application -> voice.application",
            ]
        }
        assert found.hint is not None
        assert "voice.domain -> billing.domain" not in found.hint

    def test_shared_module_edge_names_the_shared_entry(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {"gw/shared/money.py": "from gw.features.voice.domain import call\n"},
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/shared-imports-feature",))
        )

        assert found.edge == "gw.shared -> voice.domain"

    def test_scoped_feature_allowance_is_directional(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    '    allow: ["application -> application"]',
                    "    allow:\n      - from: billing.application\n"
                    "        to: voice.domain",
                ),
                "gw/features/billing/application/invoices.py": (
                    "from gw.features.voice.domain import call\n"
                ),
                "gw/features/voice/application/calls.py": (
                    "from gw.features.billing.domain import invoice\n"
                ),
                "gw/features/billing/domain/invoice.py": "",
            },
        )

        found = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert [v.path for v in found] == ["gw/features/voice/application/calls.py"]

    def test_namespace_feature_container_inside_regular_package(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "gw/features/billing/application/invoices.py": (
                    "from gw.features.voice.domain import call\n"
                )
            },
        )
        (root / "gw/features/__init__.py").unlink()

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert found.path == "gw/features/billing/application/invoices.py"
        assert found.message == (
            "feature billing must not import feature voice (application -> domain)"
        )

    def test_default_allow_disables_the_rule(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    '    allow: ["application -> application"]', "    default: allow"
                ),
                "gw/features/billing/domain/money.py": "from gw.features.voice.domain import call\n",
            },
        )

        assert (
            violations(
                root, CheckOptions(select=("architecture/cross-feature-import",))
            )
            == []
        )


BY_FEATURE = """
version: 5
project:
  root_packages: [gw]
architecture:
  features: {root: gw.features, layer_paths: by_name}
  shared: [gw.shared]
  layers:
    contracts: []
    application: [contracts]
    presentation: [application, contracts]
  cross_feature:
    dependencies:
      billing: [voice]
      reports: [billing]
    exposes:
      voice: [contracts, presentation]
      billing: [application]
"""


def _by_feature(tmp_path: Path, files: dict[str, str], *, extra: str = "") -> Path:
    modules = {
        f"gw/features/{feature}/{layer}/{name}.py": ""
        for feature in ("voice", "billing", "reports")
        for layer in ("contracts", "application", "presentation")
        for name in ("__init__", "api")
    }
    packages = {
        "gw/__init__.py": "",
        "gw/shared/__init__.py": "",
        "gw/features/__init__.py": "",
        **{
            f"gw/features/{feature}/__init__.py": ""
            for feature in ("voice", "billing", "reports")
        },
    }
    return write_project(
        tmp_path, {"smelt.yml": BY_FEATURE + extra, **packages, **modules, **files}
    )


class TestFeatureDependencies:
    @pytest.mark.parametrize(
        ("importer", "target"),
        [
            pytest.param(
                "billing/application", "voice.contracts", id="lower-layer-exposed"
            ),
            pytest.param(
                "billing/presentation", "voice.presentation", id="same-layer-exposed"
            ),
            pytest.param(
                "billing/contracts", "voice.contracts", id="same-innermost-layer"
            ),
        ],
    )
    def test_a_dependency_may_use_the_exposed_layers(
        self, tmp_path: Path, importer: str, target: str
    ) -> None:
        root = _by_feature(
            tmp_path,
            {f"gw/features/{importer}/use.py": f"import gw.features.{target}.api\n"},
        )

        assert violations(root) == []

    @pytest.mark.parametrize(
        ("importer", "target", "reason"),
        [
            pytest.param(
                "voice/application",
                "billing.application",
                "feature voice must not import feature billing "
                "(application -> application): voice does not depend on billing",
                id="reverse-direction",
            ),
            pytest.param(
                "reports/application",
                "voice.contracts",
                "feature reports must not import feature voice "
                "(application -> contracts): reports does not depend on voice",
                id="dependency-of-a-dependency",
            ),
            pytest.param(
                "billing/application",
                "voice.application",
                "feature billing must not import feature voice "
                "(application -> application): voice does not expose application",
                id="private-layer",
            ),
            pytest.param(
                "billing/application",
                "voice.presentation",
                "feature billing must not import feature voice "
                "(application -> presentation): "
                "layer application must not import presentation",
                id="exposed-but-above-the-importing-layer",
            ),
            pytest.param(
                "voice/contracts",
                "reports.application",
                "feature voice must not import feature reports "
                "(contracts -> application): voice does not depend on reports; "
                "reports does not expose application; "
                "layer contracts must not import application",
                id="every-reason",
            ),
        ],
    )
    def test_a_finding_names_each_missing_permission(
        self, tmp_path: Path, importer: str, target: str, reason: str
    ) -> None:
        root = _by_feature(
            tmp_path,
            {f"gw/features/{importer}/use.py": f"import gw.features.{target}.api\n"},
        )

        [found] = violations(root)

        assert (found.code, found.message) == (
            "architecture/cross-feature-import",
            reason,
        )

    @pytest.mark.parametrize(
        ("importer", "target", "hint"),
        [
            pytest.param(
                "reports/application",
                "voice.contracts",
                "Move the shared concept into gw.shared. If reports may rely on voice, "
                "that is a policy decision rather than a bug: add voice to "
                "architecture.cross_feature.dependencies.reports.",
                id="missing-dependency",
            ),
            pytest.param(
                "billing/application",
                "voice.application",
                "Import voice.contracts instead. Move the shared concept into gw.shared. "
                "If billing may rely on voice, that is a policy decision rather than a "
                "bug: add application to architecture.cross_feature.exposes.voice.",
                id="private-layer",
            ),
            pytest.param(
                "billing/application",
                "voice.presentation",
                "Import voice.contracts instead. Move the shared concept into gw.shared.",
                id="no-policy-entry-lifts-a-layer-rule",
            ),
            pytest.param(
                "voice/application",
                "reports.application",
                "Move the shared concept into gw.shared. If voice may rely on reports, "
                "that is a policy decision rather than a bug: add reports to "
                "architecture.cross_feature.dependencies.voice and add application to "
                "architecture.cross_feature.exposes.reports.",
                id="both-entries",
            ),
        ],
    )
    def test_the_hint_names_the_entry_that_would_permit_the_import(
        self, tmp_path: Path, importer: str, target: str, hint: str
    ) -> None:
        root = _by_feature(
            tmp_path,
            {f"gw/features/{importer}/use.py": f"import gw.features.{target}.api\n"},
        )

        [found] = violations(root)

        assert found.hint == hint

    def test_a_finding_carries_the_lists_of_both_features(self, tmp_path: Path) -> None:
        root = _by_feature(
            tmp_path,
            {
                "gw/features/billing/application/use.py": "import gw.features.voice.application.api\n"
            },
        )

        [found] = violations(root)

        assert found.expected == {
            "dependencies": ["voice"],
            "exposes": ["contracts", "presentation"],
        }

    def test_transitive_imports_need_their_own_dependency(self, tmp_path: Path) -> None:
        root = _by_feature(
            tmp_path,
            {
                "gw/features/reports/application/use.py": "import gw.features.billing.application.api\n",
                "gw/features/billing/application/api.py": "import gw.features.voice.contracts.api\n",
            },
            extra="  import_graph: {transitive: true}\n",
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/cross-feature-import",))
        )

        assert found.edge == "reports.application -> voice.contracts"
        assert [link.imported for link in found.import_chain] == [
            "gw.features.billing.application.api",
            "gw.features.voice.contracts.api",
        ]

    def test_unused_entries_are_reported_by_their_own_key(self, tmp_path: Path) -> None:
        root = _by_feature(
            tmp_path,
            {
                "gw/features/billing/application/use.py": "import gw.features.voice.contracts.api\n"
            },
        )

        report = check(root, CheckOptions(select=("meta/unused-allowance",))).report

        assert [found.message for found in report.violations] == [
            f"architecture.cross_feature.{entry} has no observed cross-feature imports"
            for entry in (
                "dependencies.reports[0] (reports -> billing)",
                "exposes.billing[0] (billing.application)",
                "exposes.voice[1] (voice.presentation)",
            )
        ]
        usage = {
            entry["key"].removeprefix("architecture.cross_feature."): entry["status"]
            for entry in coverage_of(report)["allowance_usage"]
        }
        assert usage["dependencies.billing[0]"] == "used"
        assert usage["exposes.voice[0]"] == "used"


class TestSharedImportsFeature:
    def test_distinct_indirect_targets_keep_their_own_violations(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG
                + "  import_graph: {transitive: true}\n  composition_root: [gw.bootstrap]\n",
                "gw/shared/clock.py": "from gw import helper\n",
                "gw/helper.py": "from gw.features.voice.domain import call\nfrom gw import bootstrap\n",
                "gw/bootstrap.py": "",
            },
        )

        found = violations(
            root,
            CheckOptions(
                select=(
                    "architecture/shared-imports-feature",
                    "architecture/composition-root-leak",
                )
            ),
        )

        assert {
            (v.code, v.target_module)
            for v in found
            if v.source_module == "gw.shared.clock"
        } == {
            ("architecture/shared-imports-feature", "gw.features.voice.domain.call"),
            ("architecture/composition-root-leak", "gw.bootstrap"),
        }

    def test_plain_import_chain_cannot_hide_a_feature(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "gw/shared/clock.py": "from gw import helper\n",
                "gw/helper.py": "from gw.features.voice.domain import call\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/shared-imports-feature",))
        )

        assert found.target_module == "gw.features.voice.domain.call"
        assert [link.imported for link in found.import_chain] == [
            "gw.helper",
            "gw.features.voice.domain.call",
        ]

    def test_named_facade_does_not_hide_a_feature_from_shared(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "gw/__init__.py": "from gw.features.voice.domain.call import Call\n",
                "gw/features/voice/domain/call.py": "class Call: pass\n",
                "gw/shared/clock.py": "from gw import Call\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/shared-imports-feature",))
        )

        assert found.target_module == "gw.features.voice.domain.call"
        assert len(found.import_chain) == 2

    def test_shared_importing_feature(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path, {"gw/shared/clock.py": "import gw.features.voice.domain.call\n"}
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/shared-imports-feature",))
        )

        assert (
            found.message
            == "shared module gw.shared.clock must not import feature voice"
        )

    def test_importing_a_feature_wiring_module_is_one_finding(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "  shared: [gw.shared]",
                    "  shared: [gw.shared]\n  wiring: [gw.features.voice.application.di]",
                ),
                "gw/features/voice/application/di.py": "",
                "gw/shared/clock.py": "from gw.features.voice.application import di\n",
            },
        )

        assert [v.code for v in violations(root)] == [
            "architecture/shared-imports-feature"
        ]

    def test_feature_importing_shared_is_fine(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "gw/shared/clock.py": "",
                "gw/features/voice/domain/time.py": "from gw.shared import clock\n",
            },
        )

        assert violations(root, CheckOptions(select=("architecture",))) == []


CENTRAL_CONFIG = """
version: 5
project:
  root_packages: [gw]
architecture:
  features:
    root: gw.features
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
  feature_paths:
    domain: domain
    application: application
    infrastructure: infrastructure
  layer_modules:
    infrastructure: [gw.platform]
"""


def _central(tmp_path: Path, files: dict[str, str]) -> Path:
    base = {
        "smelt.yml": CENTRAL_CONFIG,
        "gw/__init__.py": "",
        "gw/platform/__init__.py": "",
        "gw/platform/orm.py": "",
        "gw/features/__init__.py": "",
        "gw/features/voice/__init__.py": "",
        "gw/features/voice/domain/__init__.py": "",
        "gw/features/voice/domain/call.py": "",
        "gw/features/voice/infrastructure/__init__.py": "",
    }
    return write_project(tmp_path, {**base, **files})


class TestCentralModules:
    def test_facade_does_not_hide_central_infrastructure(self, tmp_path: Path) -> None:
        root = _central(
            tmp_path,
            {
                "smelt.yml": CENTRAL_CONFIG + "  import_graph: {transitive: true}\n",
                "gw/__init__.py": "from gw.platform.orm import Base\n",
                "gw/platform/orm.py": "class Base: pass\n",
                "gw/features/voice/domain/repo.py": "from gw import Base\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
        )

        assert found.target_module == "gw.platform.orm"
        assert found.edge == "voice.domain -> infrastructure"

    def test_feature_domain_must_not_import_central_infrastructure(
        self, tmp_path: Path
    ) -> None:
        root = _central(
            tmp_path,
            {"gw/features/voice/domain/repo.py": "from gw.platform.orm import Base\n"},
        )

        [found] = violations(root)

        assert (found.code, found.message) == (
            "architecture/forbidden-layer-dependency",
            "domain must not depend on infrastructure",
        )
        assert found.hint == (
            "domain depends on no other layer. Define what it needs as an "
            "abstraction in domain and implement it in an outer layer."
        )

    def test_feature_infrastructure_may_use_central_infrastructure(
        self, tmp_path: Path
    ) -> None:
        root = _central(
            tmp_path,
            {
                "gw/features/voice/infrastructure/repo.py": (
                    "from gw.platform.orm import Base\n"
                )
            },
        )

        assert violations(root) == []

    @pytest.mark.parametrize("grouped", [False, True])
    def test_central_module_must_not_import_a_feature(
        self, tmp_path: Path, grouped: bool
    ) -> None:
        config = CENTRAL_CONFIG
        if grouped:
            config = config.replace("  modules:\n    gw.platform: infrastructure\n", "")
            config = config.replace(
                "path: infrastructure,", "path: infrastructure, modules: [gw.platform],"
            )
        root = _central(
            tmp_path,
            {
                "smelt.yml": config,
                "gw/platform/settings.py": "from gw.features.voice.domain import call\n",
            },
        )

        [found] = violations(root)

        assert (found.code, found.message) == (
            "architecture/shared-imports-feature",
            "central module gw.platform.settings must not import feature voice",
        )
        assert found.expected == {
            "may_import": "shared code, central modules of its layers and "
            "third-party packages, no feature"
        }


def test_usage_groups_names_and_locations_and_distinguishes_overlap(
    tmp_path: Path,
) -> None:
    config = CONFIG.replace(
        'allow: ["application -> application"]',
        """allow:
      - "application -> application"
      - {from: voice.application, to: billing.application}
      - {from: voice.domain, to: billing.domain} # reserved for the next integration""",
    )
    root = _project(
        tmp_path,
        {
            "smelt.yml": "extends: shared.yml\nrules: {meta/unused-allowance: on}\n",
            "shared.yml": config,
            "gw/features/billing/application/api.py": "class One: pass\nclass Two: pass\n",
            "gw/features/voice/application/calls.py": "from gw.features.billing.application.api import One, Two as Other\nimport gw.features.billing.application.api\n",
        },
    )
    report = check(root).report
    [unused] = report.violations
    assert (unused.code, unused.path, unused.fix) == (
        "meta/unused-allowance",
        "shared.yml",
        None,
    )
    broad, narrow, reserved = coverage_of(report)["allowance_usage"]
    assert [broad["status"], narrow["status"], reserved["status"]] == [
        "overlapping",
        "overlapping",
        "unused",
    ]
    assert reserved["key"] == "architecture.cross_feature.allow[2]"
    assert narrow["edge_count"] == 1
    [edge] = narrow["edges"]
    assert edge["symbols"] == ["One", "Two"]
    assert [item["line"] for item in edge["locations"]] == [1, 2]
    assert edge["also_allowed_by"] == [0]


def test_allowance_usage_follows_graph_and_is_read_only_by_default(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "  import_graph: {transitive: true, type_checking: ignore}\n",
            "gw/features/voice/application/calls.py": "import gw.features.voice.domain.call\n",
            "gw/features/voice/domain/call.py": "import gw.features.billing.application\n",
            "gw/features/voice/application/second.py": "if TYPE_CHECKING:\n    import gw.features.billing.application\n",
        },
    )
    report = check(root).report
    [entry] = coverage_of(report)["allowance_usage"]
    assert entry["status"] == "used"
    [edge] = entry["edges"]
    assert edge["importer"] == "gw.features.voice.application.calls"
    assert edge["target"] == "gw.features.billing.application"
    assert edge["via"] == [
        "gw.features.voice.domain.call",
        "gw.features.billing.application",
    ]
    write_project(
        root, {"smelt.yml": CONFIG + "  import_graph: {type_checking: ignore}\n"}
    )
    direct = check(root).report
    assert coverage_of(direct)["allowance_usage"][0]["status"] == "unused"
    assert "meta/unused-allowance" not in {v.code for v in direct.violations}


@pytest.mark.parametrize(
    ("extra", "paths"),
    [
        pytest.param({}, ("gw/features/voice",), id="partial-selection"),
        pytest.param(
            {"gw/features/voice/application/dynamic.py": "__import__(name)\n"},
            (),
            id="dynamic-import",
        ),
        pytest.param(
            {
                "gw/features/voice/application/missing.py": "import gw.features.billing.application.unknown\n"
            },
            (),
            id="unresolved-import",
        ),
        pytest.param({"gw/unclassified.py": "x = 1\n"}, (), id="unclassified-module"),
    ],
)
def test_incomplete_analysis_cannot_establish_unused_allowance(
    tmp_path: Path, extra: dict[str, str], paths: tuple[str, ...]
) -> None:
    root = _project(tmp_path, extra)
    report = check(
        root, CheckOptions(select=("meta/unused-allowance",), paths=paths)
    ).report
    assert report.violations == ()
    assert coverage_of(report)["allowance_usage"][0]["status"] == "unassessed"


def test_allowances_belong_to_the_workspace_member(tmp_path: Path) -> None:
    path = "services/api/smelt.yml"
    policy = (
        MEMBER_ARCHITECTURES[path].rstrip()
        + '\n          cross_feature: {allow: ["domain -> domain"]}\n'
    )
    root = write_project(tmp_path, {**MEMBER_ARCHITECTURES, path: policy})
    report = check(root, CheckOptions(select=("meta/unused-allowance",))).report
    [usage] = coverage_of(report)["allowance_usage"]
    assert usage["key"] == "members.services/api.architecture.cross_feature.allow[0]"
    assert usage["source"] == path
    assert usage["status"] == "used"
    assert usage["edge_count"] == 1


def test_omitted_member_prevents_unused_allowance_advice(tmp_path: Path) -> None:
    path = "services/api/smelt.yml"
    policy = (
        MEMBER_ARCHITECTURES[path].rstrip()
        + '\n          cross_feature: {allow: ["application -> application"]}\n'
    )
    root = write_project(
        tmp_path,
        {
            **MEMBER_ARCHITECTURES,
            path: policy,
            "packages/empty/pyproject.toml": '[project]\nname = "empty"\n',
        },
    )
    report = check(root, CheckOptions(select=("meta/unused-allowance",))).report
    [usage] = coverage_of(report)["allowance_usage"]
    assert usage["status"] == "unassessed"
    assert usage["reason"] == "omitted workspace members"
    assert report.violations == ()


_PLUGINS = """
version: 5
project: {root_packages: [app]}
architecture:
  features: {root: app.plugins, include_modules: INCLUDE}
  layers:
    sdk: [plugins, core]
    plugins: [core]
    core: []
  layer_modules:
    sdk: [app]
    plugins: [app.plugins]
    core: [app.core]
"""

_PLUGIN_FILES = {
    "app/__init__.py": "from app.plugins import Skills, Client\n",
    "app/plugins/__init__.py": "from .skills import Skills\nfrom .mcp import Client\n",
    "app/plugins/skills.py": "from app.plugins.mcp import Client\nclass Skills: pass\n",
    "app/plugins/mcp/__init__.py": "from .client import Client\n",
    "app/plugins/mcp/client.py": "import app.plugins.skills\nfrom app.core import engine\nclass Client: pass\n",
    "app/core/__init__.py": "",
    "app/core/engine.py": "import app.plugins\n",
}
_GRID = CheckOptions(
    select=(
        "architecture/cross-feature-import",
        "architecture/forbidden-layer-dependency",
        "architecture/shared-imports-feature",
        "architecture/unclassified-module",
    )
)


def test_plugins_inside_a_layer_are_features_that_must_not_import_each_other(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path, {"smelt.yml": _PLUGINS.replace("INCLUDE", "true"), **_PLUGIN_FILES}
    )

    result = check(root, _GRID)

    assert sorted((v.code, v.source_module) for v in result.report.violations) == [
        ("architecture/cross-feature-import", "app.plugins.mcp.client"),
        ("architecture/cross-feature-import", "app.plugins.skills"),
        ("architecture/forbidden-layer-dependency", "app.core.engine"),
    ]
    for path, feature, central in [
        ("app/plugins/skills.py", "skills", False),
        ("app/plugins/mcp/client.py", "mcp", False),
        ("app/plugins/__init__.py", None, True),
    ]:
        target = resolve_target(result.context, path)
        brief = build_briefing(result.context, target, result.report).to_json()
        assert (brief["feature"], brief["layer"], brief["central"]) == (
            feature,
            "plugins",
            central,
        )


def test_child_modules_are_features_only_when_included(tmp_path: Path) -> None:
    root = write_project(
        tmp_path, {"smelt.yml": _PLUGINS.replace("INCLUDE", "false"), **_PLUGIN_FILES}
    )

    assert sorted((v.code, v.source_module) for v in violations(root, _GRID)) == [
        ("architecture/forbidden-layer-dependency", "app.core.engine"),
        ("architecture/shared-imports-feature", "app.plugins.skills"),
    ]
