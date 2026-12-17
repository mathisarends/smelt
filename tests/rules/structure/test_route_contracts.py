from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "frameworks/missing-route-contract"
CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=(RULE,))
ROUTER_PATH = "app/router.py"
HEADER = "from fastapi import APIRouter\nrouter = APIRouter()\n"
ENDPOINT = "async def create_task() -> Task: ...\n"
BARE = '@router.post("/tasks")\n' + ENDPOINT


def _project(
    tmp_path: Path, source: str, *, path: str = ROUTER_PATH, config: str = CONFIG
) -> Path:
    return write_project(
        tmp_path, {"smelt.yml": config, "app/__init__.py": "", path: source}
    )


def _route(arguments: str) -> str:
    return f'{HEADER}@router.post("/tasks", {arguments})\n{ENDPOINT}'


def test_a_route_declares_its_contract(tmp_path: Path) -> None:
    root = _project(tmp_path, HEADER + BARE)

    [finding] = violations(root, OPTIONS)

    assert (finding.code, finding.path, finding.line) == (RULE, ROUTER_PATH, 3)
    assert finding.message == (
        "route create_task does not declare operation_id, status_code or response_model"
    )
    assert finding.expected == {
        "name": "create_task",
        "missing": ["operation_id", "status_code", "response_model"],
    }


@pytest.mark.parametrize(
    ("arguments", "missing"),
    [
        ("status_code=201, response_model=Task", ["operation_id"]),
        ("operation_id='create_task', response_model=Task", ["status_code"]),
        ("operation_id='create_task', status_code=201", ["response_model"]),
        (
            "operation_id=None, status_code=None, response_model=None",
            ["operation_id", "status_code"],
        ),
        ("response=CanonResponse.empty()", ["operation_id"]),
        (
            "operation_id='create_task', response=None",
            ["status_code", "response_model"],
        ),
        (
            "include_in_schema=True, operation_id='create_task', status_code=201",
            ["response_model"],
        ),
    ],
)
def test_only_missing_declarations_are_named(
    tmp_path: Path, arguments: str, missing: list[str]
) -> None:
    root = _project(tmp_path, _route(arguments))

    [finding] = violations(root, OPTIONS)

    assert finding.expected == {"name": "create_task", "missing": missing}
    assert finding.hint is not None
    assert all(name in finding.hint for name in missing)


@pytest.mark.parametrize(
    "source",
    [
        HEADER.replace("fastapi", "fastapi_canon") + BARE,
        "from fastapi import FastAPI\nrouter = FastAPI()\n" + BARE,
        "import fastapi as api\nrouter: api.APIRouter = api.APIRouter()\n" + BARE,
        HEADER + BARE.replace("post(", "api_route("),
        HEADER + BARE.replace("async def", "def"),
    ],
)
def test_recognized_route_spellings(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert [finding.line for finding in violations(root, OPTIONS)] == [3]


def test_every_decorator_of_an_endpoint_is_a_route(tmp_path: Path) -> None:
    root = _project(tmp_path, HEADER + '@router.put("/tasks")\n' + BARE)

    assert [finding.line for finding in violations(root, OPTIONS)] == [3, 4]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            _route("operation_id='create_task', status_code=201, response_model=Task"),
            id="declared",
        ),
        pytest.param(
            _route("operation_id='create_task', status_code=204, response_model=None"),
            id="declared-without-a-body",
        ),
        pytest.param(
            _route("operation_id='create_task', response=CanonResponse.empty()"),
            id="canon-response",
        ),
        pytest.param(_route("include_in_schema=False"), id="hidden-route"),
        pytest.param(_route("include_in_schema=DEBUG"), id="conditionally-hidden"),
        pytest.param(
            HEADER.replace("APIRouter()", "APIRouter(include_in_schema=False)") + BARE,
            id="hidden-router",
        ),
        pytest.param(_route("**CONTRACT"), id="unpacked-arguments"),
        pytest.param(HEADER + BARE.replace("post(", "websocket("), id="websocket"),
        pytest.param(
            HEADER.replace("from fastapi ", "from app.http ") + BARE, id="other-class"
        ),
        pytest.param(HEADER + "router = wrap(router)\n" + BARE, id="rebound-router"),
        pytest.param("from app.http import *\n" + HEADER + BARE, id="star-import"),
        pytest.param(
            "import fastapi\nfrom app.tasks import router\n" + BARE,
            id="imported-router",
        ),
    ],
)
def test_other_routes_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert violations(root, OPTIONS) == []


def test_tests_may_declare_minimal_routes(tmp_path: Path) -> None:
    root = _project(tmp_path, HEADER + BARE, path="tests/test_router.py")

    assert violations(root, OPTIONS) == []


def test_the_rule_is_off_until_the_policy_names_it(tmp_path: Path) -> None:
    root = _project(tmp_path, HEADER + BARE)
    assert violations(root) == []

    _project(tmp_path, HEADER + BARE, config=CONFIG + f"rules: {{{RULE}: on}}\n")

    assert [(v.code, v.severity.value) for v in violations(root)] == [(RULE, "error")]
