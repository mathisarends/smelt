from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "fastapi/redundant-router-name"
CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=(RULE,))
ROUTER_PATH = "app/release/router.py"
ENDPOINT = '@release_router.post("/release")\nasync def release() -> None: ...\n'
SOURCE = (
    "from fastapi import APIRouter\n"
    'release_router = APIRouter(tags=["worker"])\n' + ENDPOINT
)
CANON_SOURCE = SOURCE.replace("from fastapi ", "from fastapi_canon ").replace(
    "APIRouter", "Router"
)


def _project(
    tmp_path: Path, source: str, *, path: str = ROUTER_PATH, config: str = CONFIG
) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/release/__init__.py": "",
            path: source,
        },
    )


def test_the_only_router_of_a_module_is_named_router(tmp_path: Path) -> None:
    root = _project(tmp_path, SOURCE)

    [finding] = violations(root, OPTIONS)

    assert (finding.code, finding.path, finding.line) == (RULE, ROUTER_PATH, 2)
    assert finding.message == (
        "the module's only router is named release_router instead of router"
    )
    assert finding.expected == {
        "name": "release_router",
        "suggested_name": "router",
        "automatic_rename": False,
    }


@pytest.mark.parametrize(
    "source",
    [
        SOURCE.replace("from fastapi ", "from fastapi.routing "),
        SOURCE.replace("from fastapi ", "from fastapi_canon "),
        SOURCE.replace("from fastapi ", "from fastapi_canon.routing.api_router "),
        CANON_SOURCE,
        CANON_SOURCE.replace("fastapi_canon ", "fastapi_canon.routing.api_router "),
        SOURCE.replace("import APIRouter", "import APIRouter as Router").replace(
            "= APIRouter", "= Router"
        ),
        SOURCE.replace("from fastapi import APIRouter", "import fastapi as api")
        .replace("release_router = ", "release_router: api.APIRouter = ")
        .replace("= APIRouter", "= api.APIRouter"),
        SOURCE + "release_router.include_router(other)\n",
    ],
)
def test_recognized_router_spellings(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert [finding.line for finding in violations(root, OPTIONS)] == [2]


@pytest.mark.parametrize(
    ("path", "advice"),
    [
        (ROUTER_PATH, "Import it without an alias unless"),
        ("app/release/pages.py", "from .pages import router as pages_router."),
        ("app/release/__init__.py", "from .release import router as release_router."),
    ],
)
def test_the_hint_names_the_import_for_several_routers(
    tmp_path: Path, path: str, advice: str
) -> None:
    root = _project(tmp_path, SOURCE, path=path)

    [finding] = violations(root, OPTIONS)

    assert finding.hint is not None
    assert finding.hint.startswith("Rename release_router to router;")
    assert advice in finding.hint


def test_aliases_where_several_routers_meet_stay_quiet(tmp_path: Path) -> None:
    named = SOURCE.replace("release_router", "router")
    root = _project(tmp_path, named, path="app/release/api.py")
    _project(tmp_path, named, path="app/release/pages.py")
    _project(
        tmp_path,
        "from .api import router as api_router\n"
        "from .pages import router as pages_router\n"
        "ROUTERS = (api_router, pages_router)\n",
    )

    assert violations(root, OPTIONS) == []


def test_a_private_router_stays_private(tmp_path: Path) -> None:
    root = _project(tmp_path, SOURCE.replace("release_router", "_release_router"))

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_router"
    assert finding.hint == (
        "Rename _release_router to _router; update references, imports and exports."
    )


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(SOURCE.replace("release_router", "router"), id="conforming"),
        pytest.param(
            SOURCE.replace("release_router", "_router"), id="conforming-private"
        ),
        pytest.param(SOURCE + "admin_router = APIRouter()\n", id="several-routers"),
        pytest.param(
            "from fastapi import APIRouter\n"
            "from app.user.router import router\n"
            "authenticated = APIRouter()\n"
            "authenticated.include_router(router)\n",
            id="wrapper",
        ),
        pytest.param(
            SOURCE + "from app.user.router import router\n", id="name-in-use-by-import"
        ),
        pytest.param(
            SOURCE + "def mount(router): router.include_router(release_router)\n",
            id="name-in-use-by-parameter",
        ),
        pytest.param(SOURCE + "release_router = wrap(release_router)\n", id="rebound"),
        pytest.param(
            SOURCE.replace("from fastapi ", "from app.http "), id="other-class"
        ),
        pytest.param(
            CANON_SOURCE.replace("from fastapi_canon ", "from fastapi "),
            id="not-a-fastapi-name",
        ),
        pytest.param(
            SOURCE.replace("release_router =", "APIRouter = Custom\nrelease_router ="),
            id="shadowed-constructor",
        ),
        pytest.param("from app.http import *\n" + SOURCE, id="star-import"),
        pytest.param(
            "from fastapi import APIRouter\n"
            "def build() -> APIRouter:\n"
            "    release_router = APIRouter()\n"
            '    @release_router.post("/release")\n'
            "    async def release() -> None: ...\n"
            "    return release_router\n",
            id="factory",
        ),
    ],
)
def test_other_router_modules_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert violations(root, OPTIONS) == []


def test_tests_may_name_their_routers_freely(tmp_path: Path) -> None:
    root = _project(tmp_path, SOURCE, path="tests/test_release.py")

    assert violations(root, OPTIONS) == []


def test_the_rule_is_off_until_the_policy_names_it(tmp_path: Path) -> None:
    root = _project(tmp_path, SOURCE)
    assert violations(root) == []

    _project(tmp_path, SOURCE, config=CONFIG + f"rules: {{{RULE}: on}}\n")

    assert [(v.code, v.severity.value) for v in violations(root)] == [(RULE, "error")]
