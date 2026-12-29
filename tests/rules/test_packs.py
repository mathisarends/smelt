from __future__ import annotations

from textwrap import dedent
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import add_rules, codes_at, pack_project, violations

if TYPE_CHECKING:
    from pathlib import Path

ROUTE_RULE = "fastapi/missing-route-contract"
ROUTE_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
ROUTE_OPTIONS = CheckOptions(select=(ROUTE_RULE,))
ROUTE_ROUTER_PATH = "app/router.py"
ROUTE_HEADER = "from fastapi import APIRouter\nrouter = APIRouter()\n"
ROUTE_ENDPOINT = "async def create_task() -> Task: ...\n"
BARE = '@router.post("/tasks")\n' + ROUTE_ENDPOINT


def _route_project(
    tmp_path: Path,
    source: str,
    *,
    path: str = ROUTE_ROUTER_PATH,
    config: str = ROUTE_CONFIG,
) -> Path:
    return pack_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", path: source},
        packs=("fastapi",),
    )


def _decorated_route(arguments: str) -> str:
    return f'{ROUTE_HEADER}@router.post("/tasks", {arguments})\n{ROUTE_ENDPOINT}'


def test_a_route_declares_its_contract(tmp_path: Path) -> None:
    root = _route_project(tmp_path, ROUTE_HEADER + BARE)

    [finding] = violations(root, ROUTE_OPTIONS)

    assert (finding.code, finding.path, finding.line) == (
        ROUTE_RULE,
        ROUTE_ROUTER_PATH,
        3,
    )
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
        (
            "include_in_schema=True, operation_id='create_task', status_code=201",
            ["response_model"],
        ),
    ],
)
def test_only_missing_declarations_are_named(
    tmp_path: Path, arguments: str, missing: list[str]
) -> None:
    root = _route_project(tmp_path, _decorated_route(arguments))

    [finding] = violations(root, ROUTE_OPTIONS)

    assert finding.expected == {"name": "create_task", "missing": missing}
    assert finding.hint is not None
    assert all(name in finding.hint for name in missing)


@pytest.mark.parametrize(
    "source",
    [
        "from fastapi import FastAPI\nrouter = FastAPI()\n" + BARE,
        "import fastapi as api\nrouter: api.APIRouter = api.APIRouter()\n" + BARE,
        ROUTE_HEADER + BARE.replace("post(", "api_route("),
        ROUTE_HEADER + BARE.replace("async def", "def"),
    ],
)
def test_recognized_route_spellings(tmp_path: Path, source: str) -> None:
    root = _route_project(tmp_path, source)

    assert [finding.line for finding in violations(root, ROUTE_OPTIONS)] == [3]


def test_every_decorator_of_an_endpoint_is_a_route(tmp_path: Path) -> None:
    root = _route_project(tmp_path, ROUTE_HEADER + '@router.put("/tasks")\n' + BARE)

    assert [finding.line for finding in violations(root, ROUTE_OPTIONS)] == [3, 4]


def test_canon_inference_and_explicit_overrides_are_both_valid(tmp_path: Path) -> None:
    root = _route_project(
        tmp_path,
        """
        from fastapi import status
        from fastapi_canon import APIRouter, CanonResponse

        router = APIRouter(prefix="/sessions")

        @router.post("/{session_id}/star")
        async def star_session(session_id: UUID) -> SessionResponse: ...

        @router.post("", status_code=status.HTTP_201_CREATED)
        async def create_session() -> SessionResponse: ...

        @router.delete("/{session_id}", response=CanonResponse.empty())
        async def delete_session(session_id: UUID) -> None: ...

        @router.get("/{session_id}", operation_id="get_session")
        async def get_session_by_id(session_id: UUID) -> SessionResponse: ...

        @router.get("", response_model=PublicSessions)
        def list_sessions() -> InternalSessions: ...

        @router.get("/export", response_model=None)
        def export_sessions() -> Export: ...
        """,
    )

    assert violations(root, ROUTE_OPTIONS) == []


def test_only_plain_fastapi_decorators_require_metadata(tmp_path: Path) -> None:
    root = _route_project(
        tmp_path,
        """
        import fastapi_canon as canon
        from fastapi_canon.routing.api_router import APIRouter as CanonRouter
        from fastapi import APIRouter, FastAPI

        sessions = canon.APIRouter(namespace="sessions")
        custom = CanonRouter(generate_unique_id_function=make_id)
        plain = APIRouter()
        app = FastAPI()

        @sessions.get("/")
        @custom.get("/")
        @plain.get("/")
        @app.get("/")
        def read() -> SessionResponse: ...
        """,
    )

    assert [finding.line for finding in violations(root, ROUTE_OPTIONS)] == [12, 13]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            _decorated_route(
                "operation_id='create_task', status_code=201, response_model=Task"
            ),
            id="declared",
        ),
        pytest.param(
            _decorated_route(
                "operation_id='create_task', status_code=204, response_model=None"
            ),
            id="declared-without-a-body",
        ),
        pytest.param(_decorated_route("include_in_schema=False"), id="hidden-route"),
        pytest.param(
            _decorated_route("include_in_schema=DEBUG"), id="conditionally-hidden"
        ),
        pytest.param(
            ROUTE_HEADER.replace("APIRouter()", "APIRouter(include_in_schema=False)")
            + BARE,
            id="hidden-router",
        ),
        pytest.param(_decorated_route("**CONTRACT"), id="unpacked-arguments"),
        pytest.param(
            ROUTE_HEADER + BARE.replace("post(", "websocket("), id="websocket"
        ),
        pytest.param(
            ROUTE_HEADER.replace("from fastapi ", "from app.http ") + BARE,
            id="other-class",
        ),
        pytest.param(
            ROUTE_HEADER + "router = wrap(router)\n" + BARE, id="rebound-router"
        ),
        pytest.param(
            "from app.http import *\n" + ROUTE_HEADER + BARE, id="star-import"
        ),
        pytest.param(
            "import fastapi\nfrom app.tasks import router\n" + BARE,
            id="imported-router",
        ),
    ],
)
def test_other_routes_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _route_project(tmp_path, source)

    assert violations(root, ROUTE_OPTIONS) == []


def test_tests_may_declare_minimal_routes(tmp_path: Path) -> None:
    root = _route_project(tmp_path, ROUTE_HEADER + BARE, path="tests/test_router.py")

    assert violations(root, ROUTE_OPTIONS) == []


def test_the_rule_is_off_until_the_policy_names_it(tmp_path: Path) -> None:
    root = _route_project(tmp_path, ROUTE_HEADER + BARE)
    assert violations(root) == []

    _route_project(
        tmp_path,
        ROUTE_HEADER + BARE,
        config=ROUTE_CONFIG + f"rules: {{{ROUTE_RULE}: on}}\n",
    )

    assert [v.code for v in violations(root)] == [ROUTE_RULE]


ROUTER_RULE = "fastapi/redundant-router-name"
ROUTER_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
ROUTER_OPTIONS = CheckOptions(select=(ROUTER_RULE,))
ROUTER_ROUTER_PATH = "app/release/router.py"
ROUTER_ENDPOINT = '@release_router.post("/release")\nasync def release() -> None: ...\n'
ROUTER_SOURCE = (
    "from fastapi import APIRouter\n"
    'release_router = APIRouter(tags=["worker"])\n' + ROUTER_ENDPOINT
)
CANON_SOURCE = ROUTER_SOURCE.replace("from fastapi ", "from fastapi_canon ").replace(
    "APIRouter", "Router"
)


def _router_project(
    tmp_path: Path,
    source: str,
    *,
    path: str = ROUTER_ROUTER_PATH,
    config: str = ROUTER_CONFIG,
) -> Path:
    return pack_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/release/__init__.py": "",
            path: source,
        },
        packs=("fastapi",),
    )


def test_the_only_router_of_a_module_is_named_router(tmp_path: Path) -> None:
    root = _router_project(tmp_path, ROUTER_SOURCE)

    [finding] = violations(root, ROUTER_OPTIONS)

    assert (finding.code, finding.path, finding.line) == (
        ROUTER_RULE,
        ROUTER_ROUTER_PATH,
        2,
    )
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
        ROUTER_SOURCE.replace("from fastapi ", "from fastapi.routing "),
        ROUTER_SOURCE.replace("from fastapi ", "from fastapi_canon "),
        ROUTER_SOURCE.replace(
            "from fastapi ", "from fastapi_canon.routing.api_router "
        ),
        CANON_SOURCE,
        CANON_SOURCE.replace("fastapi_canon ", "fastapi_canon.routing.api_router "),
        ROUTER_SOURCE.replace("import APIRouter", "import APIRouter as Router").replace(
            "= APIRouter", "= Router"
        ),
        ROUTER_SOURCE.replace("from fastapi import APIRouter", "import fastapi as api")
        .replace("release_router = ", "release_router: api.APIRouter = ")
        .replace("= APIRouter", "= api.APIRouter"),
        ROUTER_SOURCE + "release_router.include_router(other)\n",
    ],
)
def test_recognized_router_spellings(tmp_path: Path, source: str) -> None:
    root = _router_project(tmp_path, source)

    assert [finding.line for finding in violations(root, ROUTER_OPTIONS)] == [2]


@pytest.mark.parametrize(
    ("path", "advice"),
    [
        (ROUTER_ROUTER_PATH, "Import it without an alias unless"),
        ("app/release/pages.py", "from .pages import router as pages_router."),
        ("app/release/__init__.py", "from .release import router as release_router."),
    ],
)
def test_the_hint_names_the_import_for_several_routers(
    tmp_path: Path, path: str, advice: str
) -> None:
    root = _router_project(tmp_path, ROUTER_SOURCE, path=path)

    [finding] = violations(root, ROUTER_OPTIONS)

    assert finding.hint is not None
    assert finding.hint.startswith("Rename release_router to router;")
    assert advice in finding.hint


def test_aliases_where_several_routers_meet_stay_quiet(tmp_path: Path) -> None:
    named = ROUTER_SOURCE.replace("release_router", "router")
    root = _router_project(tmp_path, named, path="app/release/api.py")
    _router_project(tmp_path, named, path="app/release/pages.py")
    _router_project(
        tmp_path,
        "from .api import router as api_router\n"
        "from .pages import router as pages_router\n"
        "ROUTERS = (api_router, pages_router)\n",
    )

    assert violations(root, ROUTER_OPTIONS) == []


def test_a_private_router_stays_private(tmp_path: Path) -> None:
    root = _router_project(
        tmp_path, ROUTER_SOURCE.replace("release_router", "_release_router")
    )

    [finding] = violations(root, ROUTER_OPTIONS)

    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_router"
    assert finding.hint == (
        "Rename _release_router to _router; update references, imports and exports."
    )


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            ROUTER_SOURCE.replace("release_router", "router"), id="conforming"
        ),
        pytest.param(
            ROUTER_SOURCE.replace("release_router", "_router"), id="conforming-private"
        ),
        pytest.param(
            ROUTER_SOURCE + "admin_router = APIRouter()\n", id="several-routers"
        ),
        pytest.param(
            "from fastapi import APIRouter\n"
            "from app.user.router import router\n"
            "authenticated = APIRouter()\n"
            "authenticated.include_router(router)\n",
            id="wrapper",
        ),
        pytest.param(
            ROUTER_SOURCE + "from app.user.router import router\n",
            id="name-in-use-by-import",
        ),
        pytest.param(
            ROUTER_SOURCE
            + "def mount(router): router.include_router(release_router)\n",
            id="name-in-use-by-parameter",
        ),
        pytest.param(
            ROUTER_SOURCE + "release_router = wrap(release_router)\n", id="rebound"
        ),
        pytest.param(
            ROUTER_SOURCE.replace("from fastapi ", "from app.http "), id="other-class"
        ),
        pytest.param(
            CANON_SOURCE.replace("from fastapi_canon ", "from fastapi "),
            id="not-a-fastapi-name",
        ),
        pytest.param(
            ROUTER_SOURCE.replace(
                "release_router =", "APIRouter = Custom\nrelease_router ="
            ),
            id="shadowed-constructor",
        ),
        pytest.param("from app.http import *\n" + ROUTER_SOURCE, id="star-import"),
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
    root = _router_project(tmp_path, source)

    assert violations(root, ROUTER_OPTIONS) == []


def test_tests_may_name_their_routers_freely(tmp_path: Path) -> None:
    root = _router_project(tmp_path, ROUTER_SOURCE, path="tests/test_release.py")

    assert violations(root, ROUTER_OPTIONS) == []


def test_router_the_rule_is_off_until_the_policy_names_it(tmp_path: Path) -> None:
    root = _router_project(tmp_path, ROUTER_SOURCE)
    assert violations(root) == []

    _router_project(
        tmp_path,
        ROUTER_SOURCE,
        config=ROUTER_CONFIG + f"rules: {{{ROUTER_RULE}: on}}\n",
    )

    assert [v.code for v in violations(root)] == [ROUTER_RULE]


_SERVER = "fastapi-canon/redundant-server-name"
_CHANNEL = "fastapi-canon/redundant-channel-name"
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
_IMPORTS = "from fastapi_canon.integrations.mcp import McpServer as S\nfrom fastapi_canon.websockets import WebSocketChannel as C\n"


def test_roles_are_independent_and_registrations_can_live_elsewhere(
    tmp_path: Path,
) -> None:
    root = pack_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/catalog.py": _IMPORTS
            + "catalog_server = S('catalog')\n_catalog_channel = C()\n@_catalog_channel.stream()\ndef updates(): ...\n",
            "app/tools.py": "from .catalog import catalog_server\n@catalog_server.tool()\ndef lookup(): ...\n",
        },
        packs=("fastapi-canon",),
    )
    assert violations(root) == []
    for rule, line, name in [(_SERVER, 3, "server"), (_CHANNEL, 4, "_channel")]:
        found = violations(root, CheckOptions(select=(rule,)))
        assert codes_at(found) == [(rule, "app/catalog.py", line)]
        assert found[0].expected is not None
        assert found[0].expected["suggested_name"] == name


@pytest.mark.parametrize(
    "body",
    [
        "a_server = S()\nb_server = S()\na_channel = C()\nb_channel = C()",
        "server = x\na_server = S()\nchannel = y\na_channel = C()",
        "a_server = S()\na_server = x\na_channel = C()\na_channel = y",
        "S = x\nC = y\na_server = S()\na_channel = C()",
        "def build():\n    a_server = S()\n    a_channel = C()",
        "from app.x import server as a_server, channel as a_channel",
        "a_server = Other()\na_channel = Different()",
        "server = S()\n_channel = C()",
    ],
)
def test_ambiguous_or_unrelated_bindings_stay_quiet(tmp_path: Path, body: str) -> None:
    root = pack_project(
        tmp_path,
        {"smelt.yml": _CONFIG, "app/__init__.py": _IMPORTS + body},
        packs=("fastapi-canon",),
    )
    assert violations(root, CheckOptions(select=(_SERVER, _CHANNEL))) == []


DECLARATION_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
DECLARATION_OPTIONS = CheckOptions(
    select=(
        "fastapi-canon/contract-in-router",
        "fastapi-canon/contract-in-router",
    )
)
DECLARATION_ROUTER_PATH = "app/presentation/router/files.py"


def _declaration_project(
    tmp_path: Path, source: str, *, config: str = DECLARATION_CONFIG
) -> Path:
    return pack_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/platform/__init__.py": "from .schemas import CamelCaseModel as WireModel\n",
            "app/platform/schemas.py": dedent("""\
                from pydantic import BaseModel

                class CamelCaseModel(BaseModel):
                    pass
                """),
            "app/presentation/__init__.py": "",
            "app/presentation/router/__init__.py": "",
            "app/presentation/schemas.py": dedent("""\
                from pydantic import BaseModel

                class FileResponse(BaseModel):
                    path: str
                """),
            "app/presentation/errors.py": (
                "from fastapi_canon import Error\n"
                'FILE_MISSING = Error(FileNotFoundError, status=404, code="file_missing")\n'
            ),
            DECLARATION_ROUTER_PATH: source,
        },
        packs=("fastapi-canon",),
    )


@pytest.mark.parametrize("constructor", ["Router", "APIRouter"])
def test_reports_definitions_in_split_canon_router(
    tmp_path: Path, constructor: str
) -> None:
    root = _declaration_project(
        tmp_path,
        dedent("""\
            import fastapi_canon as canon
            from fastapi_canon.error import Error as Problem
            from pydantic import BaseModel as Model
            from ...platform import WireModel

            router: canon.APIRouter = canon.APIRouter()

            class CreateFileRequest(Model):
                name: str

            class FileInfo(WireModel):
                path: str

            class NewFileInfo(FileInfo):
                size: int

            FILE_ERROR: Problem = Problem(FileNotFoundError, status=404, code="file_missing")
            """).replace("canon.APIRouter", f"canon.{constructor}"),
    )
    assert [
        (finding.code, finding.path, finding.line, finding.expected)
        for finding in violations(root, DECLARATION_OPTIONS)
    ] == [
        (
            "fastapi-canon/contract-in-router",
            DECLARATION_ROUTER_PATH,
            8,
            {"name": "CreateFileRequest", "module": "schemas.py"},
        ),
        (
            "fastapi-canon/contract-in-router",
            DECLARATION_ROUTER_PATH,
            11,
            {"name": "FileInfo", "module": "schemas.py"},
        ),
        (
            "fastapi-canon/contract-in-router",
            DECLARATION_ROUTER_PATH,
            14,
            {"name": "NewFileInfo", "module": "schemas.py"},
        ),
        (
            "fastapi-canon/contract-in-router",
            DECLARATION_ROUTER_PATH,
            17,
            {"name": "FILE_ERROR", "module": "errors.py"},
        ),
    ]


def test_shared_contracts_and_handler_exceptions_stay_in_scope(tmp_path: Path) -> None:
    root = _declaration_project(
        tmp_path,
        dedent("""\
            from fastapi import HTTPException
            from fastapi_canon import APIRouter as Router

            from ..errors import FILE_MISSING
            from ..schemas import FileResponse

            router = Router(raises=[FILE_MISSING])

            @router.get("/files", response_model=FileResponse)
            def get_file():
                raise HTTPException(status_code=404)
            """),
    )
    assert violations(root, DECLARATION_OPTIONS) == []


@pytest.mark.parametrize(
    "router_source",
    [
        "from fastapi import APIRouter\nrouter = APIRouter()\n",
        "from fastapi_canon import APIRouter\nrouter = configured_router()\n",
        "from fastapi_canon import APIRouter\nAPIRouter = CustomRouter\nrouter = APIRouter()\n",
        "from fastapi_canon import APIRouter\ndef build():\n    return APIRouter()\n",
    ],
)
def test_requires_a_statically_recognized_canon_router(
    tmp_path: Path, router_source: str
) -> None:
    root = _declaration_project(
        tmp_path,
        router_source
        + dedent("""\
            from fastapi_canon import Error
            from pydantic import BaseModel

            class FileResponse(BaseModel):
                path: str

            FILE_MISSING = Error(FileNotFoundError, status=404, code="file_missing")
            """),
    )
    assert violations(root, DECLARATION_OPTIONS) == []


def test_shadowed_model_and_error_imports_are_unresolved(tmp_path: Path) -> None:
    root = _declaration_project(
        tmp_path,
        dedent("""\
            from fastapi_canon import APIRouter, Error
            from pydantic import BaseModel

            router = APIRouter()
            BaseModel = LocalModel
            Error = LocalError

            class FileResponse(BaseModel):
                path: str

            FILE_MISSING = Error()
            """),
    )
    assert violations(root, DECLARATION_OPTIONS) == []


def test_one_rule_covers_models_and_errors_together(tmp_path: Path) -> None:
    source = dedent("""\
        from fastapi_canon import APIRouter, Error
        from pydantic import BaseModel

        router = APIRouter()

        class FileResponse(BaseModel):
            path: str

        FILE_MISSING = Error(FileNotFoundError, status=404, code="file_missing")
        """)
    assert violations(_declaration_project(tmp_path, source)) == []
    config = DECLARATION_CONFIG + "rules: {fastapi-canon/contract-in-router: on}\n"
    root = _declaration_project(tmp_path, source, config=config)
    assert [(v.code, v.line) for v in violations(root)] == [
        ("fastapi-canon/contract-in-router", 6),
        ("fastapi-canon/contract-in-router", 9),
    ]


RESPONSE_RULE = "fastapi-canon/prefer-empty-response"
RESPONSE_OPTIONS = CheckOptions(select=(RESPONSE_RULE,))
RESPONSE_HEADER = """\
from fastapi import Response, status
from fastapi_canon import CanonResponse, Inject, Router

router = Router(prefix="/sessions/{session_id}")
"""
MANUAL = "return Response(status_code=204)"


def _response_project(tmp_path: Path, source: str) -> Path:
    return pack_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/router.py": source,
        },
        packs=("fastapi-canon", "fastapi"),
    )


def _response_handler(
    body: str, *, contract: str = "", header: str = RESPONSE_HEADER
) -> str:
    return (
        f'{header}@router.delete("", {contract})\n'
        "async def delete_session() -> Response:\n"
        f"    {body}\n"
    )


def test_reports_only_when_enabled_and_keeps_the_empty_contract(tmp_path: Path) -> None:
    root = _response_project(
        tmp_path,
        RESPONSE_HEADER
        + """
@router.delete("", response=CanonResponse.empty())
async def delete_session(session_id: UUID, service: Inject[Sessions]) -> Response:
    await service.delete(session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
""",
    )
    assert violations(root) == []
    add_rules(root, {RESPONSE_RULE: "on", "fastapi/missing-route-contract": "on"})

    [finding] = violations(root)

    assert (finding.code, finding.line) == (RESPONSE_RULE, 9)
    assert finding.fix is None
    assert finding.hint is not None
    assert "Keep" in finding.hint
    assert "-> None" in finding.hint
    assert "return" in finding.hint


@pytest.mark.parametrize(
    "contract",
    ["", "status_code=204", "status_code=status.HTTP_204_NO_CONTENT"],
)
def test_declares_the_status_once_on_the_decorator(
    tmp_path: Path, contract: str
) -> None:
    root = _response_project(tmp_path, _response_handler(MANUAL, contract=contract))

    [finding] = violations(root, RESPONSE_OPTIONS)

    assert finding.hint is not None
    assert "response=CanonResponse.empty()" in finding.hint
    assert "-> None" in finding.hint


def test_resolves_router_contract_response_and_status_aliases(tmp_path: Path) -> None:
    root = _response_project(
        tmp_path,
        """
        from fastapi_canon.routing.api_router import APIRouter as Router
        from fastapi_canon.response import CanonResponse as Contract
        from starlette.responses import Response as Raw
        from starlette.status import HTTP_204_NO_CONTENT as EMPTY

        router: Router = Router(namespace="sessions")

        @router.api_route("/", methods=["DELETE"], response=Contract.empty(status=EMPTY))
        def clear() -> Raw:
            return Raw(status_code=EMPTY)
        """,
    )

    [finding] = violations(root, RESPONSE_OPTIONS)

    assert finding.line == 10
    assert finding.hint is not None
    assert "Keep" in finding.hint


@pytest.mark.parametrize("constructor", ["Router", "APIRouter"])
def test_module_aliases_and_nested_function_returns(
    tmp_path: Path, constructor: str
) -> None:
    root = _response_project(
        tmp_path,
        """
        import fastapi.responses as http
        import fastapi_canon as canon
        from fastapi import status as codes

        router = canon.APIRouter()

        @router.post("/", status_code=204)
        def clear():
            def audit():
                return "deleted"
            log(audit())
            return http.Response(status_code=codes.HTTP_204_NO_CONTENT)
        """.replace("canon.APIRouter", f"canon.{constructor}"),
    )

    assert [v.line for v in violations(root, RESPONSE_OPTIONS)] == [12]


@pytest.mark.parametrize(
    "contract",
    [
        "response=CanonResponse.json()",
        "response=other.empty()",
        "response=contract",
        "response=CanonResponse.empty(status=202)",
        "response=CanonResponse.empty(status=code)",
        "response=CanonResponse.empty(**options)",
        "response=CanonResponse.empty(), status_code=200",
        "status_code=code",
        "status_code=201",
        "response_model=Result",
        "response_class=CustomResponse",
        "responses=responses",
        "**options",
    ],
)
def test_unproven_contracts_stay_quiet(tmp_path: Path, contract: str) -> None:
    root = _response_project(tmp_path, _response_handler(MANUAL, contract=contract))

    assert violations(root, RESPONSE_OPTIONS) == []


@pytest.mark.parametrize(
    "body",
    [
        "return Response()",
        "return Response(status_code=200)",
        "return Response(status_code=code)",
        "return Response(status_code=other.HTTP_204_NO_CONTENT)",
        "return Response(status_code=204, **options)",
        "return Response('body', status_code=204)",
        "return Response(status_code=204, content=b'')",
        "return Response(status_code=204, media_type='text/plain')",
        "return Response(status_code=204, headers=headers)",
        "return Response(status_code=204, background=task)",
        "reply = Response(status_code=204)\n    reply.set_cookie('key', 'v')\n    return reply",
        "class Custom(Response): pass\n    return Custom(status_code=204)",
        "Response = custom\n    return Response(status_code=204)",
        "if missing:\n        return None\n    return Response(status_code=204)",
        "if missing:\n        return Response(status_code=404)\n    return Response(status_code=204)",
        "if done:\n        return Response(status_code=204)",
    ],
)
def test_only_bare_unconditional_responses_are_reported(
    tmp_path: Path, body: str
) -> None:
    root = _response_project(
        tmp_path, _response_handler(body, contract="response=CanonResponse.empty()")
    )

    assert violations(root, RESPONSE_OPTIONS) == []


@pytest.mark.parametrize(
    "source",
    [
        _response_handler(
            MANUAL,
            header="from fastapi import APIRouter, Response\nrouter = APIRouter()\n",
        ),
        _response_handler(MANUAL, header=RESPONSE_HEADER + "router = wrap(router)\n"),
        _response_handler(
            MANUAL, header=RESPONSE_HEADER.replace("Router(prefix", "factory(prefix")
        ),
        _response_handler(
            MANUAL, header=RESPONSE_HEADER.replace("fastapi import", "app.http import")
        ),
        _response_handler(MANUAL).replace("@router.delete", "@router.websocket"),
        _response_handler(MANUAL).replace(
            "@router.delete", "@other.get('/')\n@router.delete"
        ),
        RESPONSE_HEADER + '@router.delete("", response=CanonResponse.empty())\n'
        "async def delete_session() -> None:\n    await service.delete()\n",
    ],
)
def test_other_handlers_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _response_project(tmp_path, source)

    assert violations(root, RESPONSE_OPTIONS) == []


FACTORY_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
FACTORY_OPTIONS = CheckOptions(select=("dishka/redundant-provider",))
FORWARD = "from dishka import Provider, Scope, provide\nclass AdminProvider(Provider):\n    scope = Scope.REQUEST\n    @provide\n    def query(self, session: AsyncSession) -> AdminUserQuery:\n        return SqlAdminUserQuery(session)\n"
FACTORY_SOURCE = FORWARD + (
    "\nclass SqlAdminUserQuery:\n    def __init__(self, session: AsyncSession): ...\n"
)


def _factory_project(
    tmp_path: Path, source: str = FACTORY_SOURCE, config: str = FACTORY_CONFIG
) -> Path:
    return pack_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/providers.py": source},
        packs=("dishka",),
    )


@pytest.mark.parametrize(
    "constructor",
    [
        "def __init__(self, session: list[Session], retries: int = 0): ...",
        "def __init__(self, session: Iterable[Session]): ...",
        "def __init__(self, session: list[Other]): ...",
        "def __init__(self, session: Annotated[list[Session], marker]): ...",
        "def __init__(self, session): ...",
        "def __init__(self, *sessions: Session): ...",
    ],
)
def test_factory_that_changes_constructor_dependencies_stays(
    tmp_path: Path, constructor: str
) -> None:
    source = FORWARD.replace("AsyncSession", "list[Session]")
    source += f"class SqlAdminUserQuery:\n    {constructor}\n"
    assert violations(_factory_project(tmp_path, source), FACTORY_OPTIONS) == []


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [
        ("from app.db import Session as Db", 1),
        ("from app.other import Session as Db", 0),
    ],
)
def test_constructor_resolves_dependencies_through_imports(
    tmp_path: Path, dependency: str, expected: int
) -> None:
    root = pack_project(
        tmp_path,
        {
            "smelt.yml": FACTORY_CONFIG,
            "app/__init__.py": "from .queries import SqlAdminUserQuery\n",
            "app/queries.py": (
                "from app.db import Session\n"
                "class SqlAdminUserQuery:\n"
                "    def __init__(self, db: list[Session]): ...\n"
            ),
            "app/providers.py": (
                "from app import SqlAdminUserQuery\n"
                f"{dependency}\n" + FORWARD.replace("AsyncSession", "list[Db]")
            ),
        },
        packs=("dishka",),
    )
    assert len(violations(root, FACTORY_OPTIONS)) == expected


def test_reports_constructor_forwarding_from_issue_64(tmp_path: Path) -> None:
    root = _factory_project(tmp_path)
    [finding] = violations(root, FACTORY_OPTIONS)
    assert (finding.code, finding.line) == ("dishka/redundant-provider", 5)
    assert finding.expected is not None
    assert (
        finding.expected["suggested_registration"]
        == "provide(SqlAdminUserQuery, provides=AdminUserQuery)"
    )
    assert (root / "app/providers.py").read_text() == FACTORY_SOURCE


def test_keyword_dependencies_and_decorator_options_are_preserved(
    tmp_path: Path,
) -> None:
    source = (
        FACTORY_SOURCE.replace("@provide", "@provide(scope=Scope.REQUEST, cache=False)")
        .replace("session: AsyncSession", "session: AsyncSession, user: User")
        .replace(
            "SqlAdminUserQuery(session)",
            "SqlAdminUserQuery(user=user, session=session)",
        )
    )
    root = _factory_project(tmp_path, source)
    [finding] = violations(root, FACTORY_OPTIONS)
    assert finding.expected is not None
    assert (
        finding.expected["suggested_registration"]
        == "provide(SqlAdminUserQuery, scope=Scope.REQUEST, cache=False, provides=AdminUserQuery)"
    )


@pytest.mark.parametrize(
    "source",
    [
        FORWARD,
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)",
            "return SqlAdminUserQuery(transform(session))",
        ),
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)", "yield SqlAdminUserQuery(session)"
        ),
        FACTORY_SOURCE.replace("def query", "async def query"),
        FACTORY_SOURCE.replace(
            "session: AsyncSession", "session: AsyncSession = default_session"
        ),
        FACTORY_SOURCE.replace("@provide", "@other\n    @provide"),
        FACTORY_SOURCE.replace("Provider):", "Provider, Mixin):"),
        FACTORY_SOURCE.replace("@provide", "@provide(when=condition)"),
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)", "return self.build(session)"
        ),
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)", "return SqlAdminUserQuery()"
        ),
        FACTORY_SOURCE.replace(
            "class AdminProvider", "provide = custom\nclass AdminProvider"
        ),
    ],
)
def test_nontrivial_or_uncertain_factories_are_preserved(
    tmp_path: Path, source: str
) -> None:
    assert violations(_factory_project(tmp_path, source), FACTORY_OPTIONS) == []


@pytest.mark.parametrize("decorator", ["@provide", "@provide(scope=Scope.APP)"])
def test_factory_without_dependencies_forwards_nothing(
    tmp_path: Path, decorator: str
) -> None:
    source = (
        "from dishka import Provider, Scope, provide\n"
        "class RedisProvider(Provider):\n"
        "    scope = Scope.APP\n"
        f"    {decorator}\n"
        "    def settings(self) -> RedisSettings:\n"
        "        return RedisSettings()\n"
    )
    assert violations(_factory_project(tmp_path, source), FACTORY_OPTIONS) == []


def test_aliases_and_opt_in_off_and_suppressions(tmp_path: Path) -> None:
    source = (
        FACTORY_SOURCE.replace(
            "from dishka import Provider, Scope, provide", "import dishka as di"
        )
        .replace("(Provider)", "(di.Provider)")
        .replace("Scope.REQUEST", "di.Scope.REQUEST")
        .replace("@provide", "@di.provide")
    )
    root = _factory_project(tmp_path, source)
    assert violations(root) == []
    (finding,) = violations(root, FACTORY_OPTIONS)
    assert finding.code == "dishka/redundant-provider"
    assert finding.expected is not None
    assert finding.expected["suggested_registration"] == (
        "di.provide(SqlAdminUserQuery, provides=AdminUserQuery)"
    )
    _factory_project(
        tmp_path,
        source,
        FACTORY_CONFIG
        + "overrides:\n  legacy: {match: app, rules: {dishka/redundant-provider: off}}\n",
    )
    assert violations(root, FACTORY_OPTIONS) == []
    _factory_project(
        tmp_path,
        source.replace(
            "def query(self, session: AsyncSession) -> AdminUserQuery:",
            "def query(self, session: AsyncSession) -> AdminUserQuery:  # smelt: ignore[dishka/redundant-provider] -- Retains a framework factory contract.",
        ),
    )
    assert violations(root, FACTORY_OPTIONS) == []
