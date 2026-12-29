from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from smelt.rules.dependencies.composition_root import CompositionRootLeak
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """
version: 5
project:
  root_packages: [app]
architecture:
  composition_root: [app.bootstrap]
  layers:
    application: []
  root_paths:
    application: application
  third_party:
    application: {default: allow, deny: [dishka]}
"""


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    base = {
        "smelt.yml": CONFIG,
        "app/__init__.py": "",
        "app/application/__init__.py": "",
        "app/bootstrap.py": "import dishka\nfrom app.application import service\n",
    }
    return write_project(tmp_path, {**base, **files})


BUILD = "from app.adapters.provider import provide\ndef create_app(): ...\n"


class TestCompositionRootLeak:
    @pytest.mark.parametrize("transitive", [False, True])
    @pytest.mark.parametrize(
        "consumer",
        [
            "from app import create_app as start\n",
            "import app as package\ninstance = package.create_app()\n",
        ],
        ids=["named", "qualified"],
    )
    def test_explicit_export_is_checked_at_the_consumer(
        self, tmp_path: Path, consumer: str, *, transitive: bool
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG
                + f"  import_graph: {{transitive: {str(transitive).lower()}}}\n",
                "app/__init__.py": (
                    "from .bootstrap import make_app as create_app\n"
                    "from .orders import Order\n"
                    "__all__ = ['Order', 'create_app']\n"
                ),
                "app/orders.py": "class Order: pass\n",
                "app/bootstrap.py": "def make_app(): ...\n",
                "app/application/service.py": consumer,
                "app/application/order.py": "from app import Order\n",
                "app/application/shadow.py": (
                    "import app as package\nitem = package.Order()\n"
                    "def use(package): return package.create_app()\n"
                ),
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert found.source_module == "app.application.service"
        assert found.target_module == "app.bootstrap"
        assert [link.imported for link in found.import_chain] == [
            "app",
            "app.bootstrap",
        ]

    @pytest.mark.parametrize(
        "bootstrap",
        [
            {"app/bootstrap.py": BUILD},
            {
                "app/bootstrap/__init__.py": "from .build import create_app\n",
                "app/bootstrap/build.py": BUILD,
            },
        ],
        ids=["module", "package"],
    )
    def test_unused_export_does_not_expose_what_the_root_imports(
        self, tmp_path: Path, bootstrap: dict[str, str]
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": CONFIG
                + "  wiring: [app.adapters.provider]\n"
                + "  import_graph: {transitive: true}\n",
                "app/__init__.py": (
                    "from .bootstrap import create_app\n"
                    "from .orders import Order\n"
                    "__all__ = ['Order', 'create_app']\n"
                ),
                "app/orders.py": "class Order: pass\n",
                "app/adapters/__init__.py": "",
                "app/adapters/provider.py": "def provide(): ...\n",
                "app/application/__init__.py": "",
                "app/application/order.py": "from app import Order\n",
                "app/application/service.py": "from app import create_app\n",
                **bootstrap,
            },
        )

        found = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert {v.source_module for v in found} == {"app.application.service"}
        assert "app.bootstrap" in {v.target_module for v in found}

    def test_submodule_import_does_not_hide_a_read_of_the_facade(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "app/__init__.py": (
                    "from .bootstrap import make_app\n__all__ = ['make_app']\n"
                ),
                "app/bootstrap.py": "def make_app(): ...\n",
                "app/orders.py": "class Order: pass\n",
                "app/application/service.py": (
                    "import app.orders\ninstance = app.make_app()\n"
                ),
                "app/application/order.py": (
                    "import app.orders\nitem = app.orders.Order()\n"
                ),
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert found.source_module == "app.application.service"
        assert [link.imported for link in found.import_chain] == [
            "app",
            "app.bootstrap",
        ]

    @pytest.mark.parametrize(
        "body",
        [
            "__all__ = ['other']",
            "__all__ = ['make_app']\napplication = make_app()",
            "__all__ = get_exports()",
        ],
    )
    def test_other_uses_in_the_package_still_leak(
        self, tmp_path: Path, body: str
    ) -> None:
        root = _project(
            tmp_path,
            {
                "app/__init__.py": f"from .bootstrap import make_app\n{body}\n",
                "app/bootstrap.py": "def make_app(): ...\n",
            },
        )

        [found] = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert found.source_module == "app"

    def test_plain_import_chain_cannot_hide_the_composition_root(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "app/application/service.py": "from app import bridge\n",
                "app/bridge.py": "from app import bootstrap\n",
                "app/bootstrap.py": "container = object()\n",
            },
        )

        found = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        consumer = next(
            v for v in found if v.source_module == "app.application.service"
        )
        assert consumer.target_module == "app.bootstrap"
        assert [link.imported for link in consumer.import_chain] == [
            "app.bridge",
            "app.bootstrap",
        ]

    def test_facade_does_not_hide_the_composition_root(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG + "  import_graph: {transitive: true}\n",
                "app/__init__.py": "from app.bootstrap import container\n",
                "app/bootstrap.py": "container = object()\n",
                "app/application/service.py": "from app import container\n",
            },
        )

        found = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        consumer = next(
            v for v in found if v.source_module == "app.application.service"
        )
        assert consumer.target_module == "app.bootstrap"
        assert len(consumer.import_chain) == 2

    def test_documented_bad_example_is_detected(self, tmp_path: Path) -> None:
        example = (
            CompositionRootLeak().explain().bad.replace("gateway.main", "app.bootstrap")
        )
        root = _project(tmp_path, {"app/application/service.py": example})

        [found] = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert found.target_module == "app.bootstrap"

    def test_feature_wiring_keeps_its_layer_and_can_import_across_layers(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """
                    version: 5
                    project: {root_packages: [app]}
                    architecture:
                      features: {root: app.features}
                      composition_root: [app.bootstrap]
                      wiring: [app.features.*.infrastructure.di]
                      layers:
                        domain: []
                        application: [domain]
                        infrastructure: [application, domain]
                        presentation: [application]
                      feature_paths:
                        domain: domain
                        application: application
                        infrastructure: infrastructure
                        presentation: presentation
                """,
                "app/__init__.py": "",
                "app/bootstrap.py": "from app.features.auth.infrastructure import di\n",
                "app/features/auth/__init__.py": "",
                "app/features/auth/application/__init__.py": "",
                "app/features/auth/application/service.py": "",
                "app/features/auth/infrastructure/__init__.py": "",
                "app/features/auth/infrastructure/di.py": (
                    "import dishka\n"
                    "from app.features.auth.presentation import router\n"
                    "from app.features.user.domain import account\n"
                ),
                "app/features/auth/presentation/__init__.py": "",
                "app/features/auth/presentation/router.py": "",
                "app/features/user/__init__.py": "",
                "app/features/user/domain/__init__.py": "",
                "app/features/user/domain/account.py": "",
            },
        )

        outcome = check(
            root,
            CheckOptions(
                select=(
                    "architecture/forbidden-layer-dependency",
                    "architecture/cross-feature-import",
                    "architecture/composition-root-leak",
                )
            ),
        )

        assert outcome.report.violations == ()
        info = outcome.context.model.info("app.features.auth.infrastructure.di")
        assert info is not None
        assert (info.feature, info.layer, info.wiring) == (
            "auth",
            "infrastructure",
            True,
        )

    def test_regular_module_must_not_import_feature_wiring(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """
                    version: 5
                    project: {root_packages: [app]}
                    architecture:
                      features: {root: app.features}
                      composition_root: [app.bootstrap]
                      wiring: [app.features.auth.infrastructure.di]
                      layers:
                        application: []
                        infrastructure: []
                      feature_paths:
                        application: application
                        infrastructure: infrastructure
                """,
                "app/__init__.py": "",
                "app/bootstrap.py": "",
                "app/features/auth/__init__.py": "",
                "app/features/auth/application/__init__.py": "",
                "app/features/auth/application/service.py": (
                    "from app.features.auth.infrastructure import di\n"
                ),
                "app/features/auth/infrastructure/__init__.py": "",
                "app/features/auth/infrastructure/di.py": "",
            },
        )

        found = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert [v.message for v in found] == [
            "app.features.auth.application.service must not import the wiring module "
            "app.features.auth.infrastructure.di"
        ]

    def test_provider_package_may_export_its_wiring(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "  composition_root: [app.bootstrap]",
                    "  composition_root: [app.bootstrap]\n"
                    "  wiring: [app.providers.database]",
                ),
                "app/providers/__init__.py": "from app.providers.database import Provider\n",
                "app/providers/database.py": "class Provider: pass\n",
            },
        )

        assert (
            violations(
                root, CheckOptions(select=("architecture/composition-root-leak",))
            )
            == []
        )

    def test_importing_the_composition_root(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path, {"app/application/service.py": "from app import bootstrap\n"}
        )

        found = violations(
            root, CheckOptions(select=("architecture/composition-root-leak",))
        )

        assert [v.message for v in found] == [
            "app.application.service must not import the composition root app.bootstrap"
        ]
