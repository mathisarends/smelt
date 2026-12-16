from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.composition_inference import PackageSymbols
from smelt.engine.inference import infer_config
from smelt.engine.starter_config import render_config
from tests.engine.conftest import DDD_WORKSPACE, DISHKA_PROVIDER, load_rendered
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


class TestCompositionRoot:
    def test_app_factory_joins_the_composition_root(self, tmp_path: Path) -> None:
        inferred = infer_config(write_project(tmp_path, DDD_WORKSPACE))

        assert inferred is not None
        assert inferred.composition_root == [
            "backend.main",
            "backend.lifespan",
            "backend.app",
        ]

    def test_app_factory_reaching_the_wiring_through_facades(
        self, tmp_path: Path
    ) -> None:
        workspace = {
            **DDD_WORKSPACE,
            # like fastapi-canon: app.py assembles the features via their facade
            "backend/src/backend/app.py": "from backend.features import FEATURES\n",
            "backend/src/backend/features/__init__.py": (
                "from .auth import AuthProvider\nFEATURES = [AuthProvider]\n"
            ),
            "backend/src/backend/features/auth/__init__.py": (
                "from .infrastructure.di import P as AuthProvider\n"
            ),
        }

        inferred = infer_config(write_project(tmp_path, workspace))

        assert inferred is not None
        assert "backend.app" in inferred.composition_root

    def test_facade_without_wiring_does_not_make_a_composition_root(
        self, tmp_path: Path
    ) -> None:
        workspace = {
            **DDD_WORKSPACE,
            "backend/src/backend/app.py": "from backend.features import auth\n",
            "backend/src/backend/features/auth/__init__.py": (
                "from .domain.token import Token\n"
            ),
        }

        inferred = infer_config(write_project(tmp_path, workspace))

        assert inferred is not None
        assert "backend.app" not in inferred.composition_root

    @pytest.mark.parametrize(
        ("bootstrap", "is_factory"),
        [
            # shop/bootstrap/__init__.py: ``..app`` is shop/app.py
            ("from ..app import create_app\n", True),
            # ``. import app`` is shop/bootstrap/app.py, not shop/app.py
            ("from . import app\n", False),
        ],
    )
    def test_relative_imports_of_a_composition_root_package(
        self, tmp_path: Path, bootstrap: str, *, is_factory: bool
    ) -> None:
        files = {
            "shop/__init__.py": "",
            "shop/providers.py": DISHKA_PROVIDER,
            "shop/app.py": "from shop.providers import P\n",
            "shop/bootstrap/__init__.py": bootstrap,
            "shop/bootstrap/app.py": "",
        }

        inferred = infer_config(write_project(tmp_path, files))

        assert inferred is not None
        assert ("shop.app" in inferred.composition_root) is is_factory

    def test_server_target_string_and_assembly_modules(self, tmp_path: Path) -> None:
        workspace = {
            **DDD_WORKSPACE,
            # main.py names the app only as a string, the way uvicorn takes it
            "backend/src/backend/main.py": (
                'import uvicorn\nuvicorn.run("backend.app:app", port=8000)\n'
            ),
            "backend/src/backend/app.py": (
                "from web import App, Bundle\n"
                "from backend.features import FEATURES\n"
                "from backend.platform import platform_bundle\n"
                "def create_app() -> App:\n"
                "    return App(platform_bundle, *FEATURES)\n"
                "app = create_app()\n"
            ),
            "backend/src/backend/features/__init__.py": (
                "from . import auth\nFEATURES = (auth.bundle,)\n"
            ),
            "backend/src/backend/features/auth/__init__.py": (
                "from .bundle import bundle\n"
            ),
            "backend/src/backend/features/auth/bundle.py": (
                "from web import Bundle\n"
                "from .infrastructure.di import P as AuthProvider\n"
                "bundle = Bundle(providers=[AuthProvider])\n"
            ),
            "backend/src/backend/platform/__init__.py": (
                "from .assembly import platform_bundle\n"
            ),
            "backend/src/backend/platform/database/__init__.py": (
                "from .di import P as DatabaseProvider\n"
            ),
            "backend/src/backend/platform/assembly.py": (
                "from web import Bundle\n"
                "from backend.platform.database import DatabaseProvider\n"
                "platform_bundle = Bundle(providers=[DatabaseProvider])\n"
            ),
        }

        inferred = infer_config(write_project(tmp_path, workspace))

        assert inferred is not None
        assert inferred.composition_root == [
            "backend.main",
            "backend.lifespan",
            "backend.app",
        ]
        assert inferred.evidence["backend.app"].startswith(
            'backend.main serves "backend.app:app" from it; backend.app → '
        )
        assert "backend.features.auth.bundle" in inferred.wiring
        assert "backend.platform.assembly" in inferred.wiring
        assert inferred.evidence["backend.features.auth.bundle"] == (
            "backend.app → backend.features.FEATURES → "
            "backend.features.auth.bundle.bundle → "
            "backend.features.auth.infrastructure.di.P"
        )
        rendered = render_config(inferred)
        assert "    # assembles providers: backend.app → " in rendered
        config, _ = load_rendered(tmp_path, rendered)
        assert "backend.app" in config.architecture.composition_root

    def test_framework_consumers_are_no_assembly(self, tmp_path: Path) -> None:
        workspace = {
            **DDD_WORKSPACE,
            "backend/src/backend/app.py": (
                "from web import App\n"
                "from backend.lifespan import lifespan\n"
                "from backend.features.auth.presentation.router import router\n"
                "from backend.features.auth.application.service import Service\n"
                "app = App(lifespan, routers=[router], service=Service)\n"
            ),
            "backend/src/backend/features/auth/presentation/__init__.py": "",
            "backend/src/backend/features/auth/presentation/router.py": (
                "from web import Router\nrouter = Router()\n"
            ),
            # imports the wiring, but nothing it defines is built from it
            "backend/src/backend/features/auth/application/__init__.py": "",
            "backend/src/backend/features/auth/application/service.py": (
                "from backend.features.auth.infrastructure.di import P\n"
                "class Service: ...\n"
            ),
        }

        inferred = infer_config(write_project(tmp_path, workspace))

        assert inferred is not None
        assert not any("presentation" in w for w in inferred.wiring)
        assert not any("application" in w for w in inferred.wiring)

    @pytest.mark.parametrize(
        ("other_importer", "confidence"), [(False, "medium"), (True, "low")]
    )
    def test_unclassified_package_of_the_root_is_only_a_candidate(
        self, tmp_path: Path, *, other_importer: bool, confidence: str
    ) -> None:
        workspace = {
            **DDD_WORKSPACE,
            "backend/src/backend/app.py": (
                "from backend.lifespan import lifespan\n"
                "from backend.rpc import endpoint\n"
                "app = (lifespan, endpoint)\n"
            ),
            "backend/src/backend/rpc/__init__.py": "from .routes import endpoint\n",
            "backend/src/backend/rpc/routes.py": "endpoint = object()\n",
        }
        if other_importer:
            workspace["backend/src/backend/features/auth/domain/token.py"] = (
                "from backend.rpc import endpoint\n"
            )

        inferred = infer_config(write_project(tmp_path, workspace))

        assert inferred is not None
        assert "backend.rpc" not in inferred.composition_root
        [candidate] = inferred.candidates
        assert (candidate.module, candidate.confidence) == ("backend.rpc", confidence)
        assert candidate.chain == ["backend.app", "backend.rpc.routes.endpoint"]
        rendered = render_config(inferred)
        assert "    # - backend.rpc\n" in rendered
        config, _ = load_rendered(tmp_path, rendered)
        assert "backend.rpc" not in config.architecture.composition_root


def _symbols(tmp_path: Path, files: dict[str, str]) -> PackageSymbols:
    write_project(tmp_path, files)
    return PackageSymbols.read([tmp_path / "shop"])


class TestPackageSymbols:
    def test_modules_resolve_to_their_file_or_package(self, tmp_path: Path) -> None:
        symbols = _symbols(
            tmp_path,
            {"shop/__init__.py": "", "shop/app.py": "", "shop/db/__init__.py": ""},
        )

        assert symbols.module_file("shop.app") == tmp_path / "shop/app.py"
        assert symbols.module_file("shop.db") == tmp_path / "shop/db/__init__.py"
        assert symbols.module_file("other.app") is None

    def test_relative_imports_resolve_from_the_package(self, tmp_path: Path) -> None:
        symbols = _symbols(
            tmp_path,
            {
                "shop/__init__.py": "",
                "shop/db/__init__.py": "from .orm import Session\n",
                "shop/db/orm.py": "",
            },
        )

        assert "shop.db.orm.Session" in symbols.module_imports("shop.db")

    def test_a_root_refers_by_import_or_server_target(self, tmp_path: Path) -> None:
        symbols = _symbols(
            tmp_path,
            {
                "shop/__init__.py": "",
                "shop/main.py": 'import uvicorn\nuvicorn.run("shop.app:app")\n',
                "shop/app.py": "",
                "shop/cli.py": "import shop.app\n",
            },
        )

        assert symbols.reference("shop.cli", "shop.app") == "imports"
        assert (
            symbols.reference("shop.main", "shop.app") == 'serves "shop.app:app" from'
        )
        assert symbols.reference("shop.app", "shop.cli") is None

    def test_a_facade_reaches_the_wiring_it_reexports(self, tmp_path: Path) -> None:
        symbols = _symbols(
            tmp_path,
            {
                "shop/__init__.py": "",
                "shop/features/__init__.py": "from .di import P\n",
                "shop/features/di.py": DISHKA_PROVIDER,
                "shop/plain/__init__.py": "from .models import Model\n",
                "shop/plain/models.py": "class Model: ...\n",
            },
        )

        assert symbols.reaches("shop.features", ["shop.features.di"])
        assert not symbols.reaches("shop.plain", ["shop.features.di"])

    def test_a_trace_follows_the_symbols_a_root_uses(self, tmp_path: Path) -> None:
        symbols = _symbols(
            tmp_path,
            {
                "shop/__init__.py": "",
                "shop/app.py": "from shop.wiring import build\napp = build()\n",
                "shop/wiring.py": "from shop.di import P\ndef build():\n    return P()\n",
                "shop/di.py": DISHKA_PROVIDER,
            },
        )

        trace = symbols.trace("shop.app")

        assert trace[("shop.wiring", "build")] == ("shop.app", None)
        assert trace[("shop.di", "P")] == ("shop.wiring", "build")
