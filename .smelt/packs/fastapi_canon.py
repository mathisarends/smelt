from smelt.rules import (
    Handlers,
    ResponseKeywords,
    RulePack,
    instance_name,
    redundant_response,
    separate_declarations,
)

pack = RulePack(
    "fastapi-canon",
    handlers=Handlers(
        constructors=(
            "fastapi_canon.Router",
            "fastapi_canon.routing.api_router.Router",
            "fastapi_canon.APIRouter",
            "fastapi_canon.routing.api_router.APIRouter",
        ),
        methods=(
            "api_route",
            "delete",
            "get",
            "head",
            "options",
            "patch",
            "post",
            "put",
            "trace",
        ),
    ),
    annotation_wrappers=("fastapi_canon.Inject",),
)

pack.require(
    "contract-in-router",
    separate_declarations(
        constructors=(
            "fastapi_canon.Router",
            "fastapi_canon.routing.api_router.Router",
            "fastapi_canon.APIRouter",
            "fastapi_canon.routing.api_router.APIRouter",
        ),
        description="FastAPI Canon router",
        bases=(
            "pydantic.BaseModel",
            "pydantic.main.BaseModel",
            "pydantic.v1.BaseModel",
            "pydantic.v1.main.BaseModel",
        ),
        class_kind="wire model",
        class_file="schemas.py",
        factories=("fastapi_canon.Error", "fastapi_canon.error.Error"),
        value_kind="HTTP error",
        value_file="errors.py",
    ),
    imports=("fastapi_canon",),
    summary="A FastAPI Canon router defines a wire model or HTTP error.",
    rationale=(
        "A router should compose its transport contract from imported definitions. "
        "In modules assigning a FastAPI Canon Router (APIRouter before 0.42) at "
        "module scope, check locally defined Pydantic wire models and direct Error "
        "assignments. Aliases are recognized. Imported contracts, router factories "
        "and plain FastAPI routers are outside scope."
    ),
    bad=(
        "from fastapi_canon import Error, Router\n"
        "from pydantic import BaseModel\n"
        "\n"
        "router = Router()\n"
        "class Query(BaseModel):\n"
        "    text: str\n"
        "MISSING = Error(KeyError, status=404, code='missing')"
    ),
    good=(
        "from fastapi_canon import Router\n"
        "from .schemas import Query\n"
        "from .errors import MISSING\n"
        "\n"
        "router = Router(raises=[MISSING])"
    ),
    fix=(
        "Move wire models to schemas.py and HTTP error values to errors.py, then "
        "import those definitions into the router."
    ),
    hint="Keep FastAPI Canon models and public errors outside router modules",
    subject="{name}",
)

pack.require(
    "prefer-empty-response",
    redundant_response(
        constructors=(
            "fastapi_canon.Router",
            "fastapi_canon.routing.api_router.Router",
            "fastapi_canon.APIRouter",
            "fastapi_canon.routing.api_router.APIRouter",
        ),
        methods=(
            "api_route",
            "delete",
            "get",
            "head",
            "options",
            "patch",
            "post",
            "put",
            "trace",
        ),
        responses=(
            "fastapi.Response",
            "fastapi.responses.Response",
            "starlette.responses.Response",
        ),
        contracts=(
            "fastapi_canon.CanonResponse.empty",
            "fastapi_canon.response.CanonResponse.empty",
        ),
        status=204,
        constants=(
            "fastapi.status.HTTP_204_NO_CONTENT",
            "starlette.status.HTTP_204_NO_CONTENT",
        ),
        replacement="CanonResponse.empty()",
        handler="FastAPI Canon handler",
        keywords=ResponseKeywords(
            skip_constructor=("responses", "default_response_class", "route_class"),
            skip_decorator=("responses", "response_class", "openapi_extra"),
            model="response_model",
            status="status_code",
            contract="response",
            contract_status="status",
            contract_metadata=("description",),
        ),
    ),
    imports=("fastapi_canon",),
    summary="A FastAPI Canon handler builds a bare Response for HTTP 204.",
    rationale=(
        "CanonResponse.empty() declares a 204 with no body. A manual Response lets "
        "the handler change the status independently of the decorator. Smelt "
        "checks a single HTTP decorator on a fastapi_canon.Router (APIRouter "
        "before 0.42) assigned once at module scope. The handler must end with its "
        "only return, a direct FastAPI or Starlette Response whose sole argument "
        "is status_code=204 or status_code=status.HTTP_204_NO_CONTENT. Import "
        "aliases count. The route may omit the contract, declare a matching "
        "status_code or use CanonResponse.empty() with its default or an explicit "
        "204. Smelt skips mixed returns, unknown or conflicting contracts, custom "
        "response classes, extra response arguments and plain FastAPI routes."
    ),
    bad=(
        "from fastapi import Response, status\n"
        "from fastapi_canon import CanonResponse, Inject, Router\n"
        "\n"
        'router = Router(prefix="/sessions/{session_id}")\n'
        "\n"
        '@router.delete("", response=CanonResponse.empty())\n'
        "async def delete_session(session_id: UUID, service: Inject[Sessions]) -> "
        "Response:\n"
        "    await service.delete(session_id)\n"
        "    return Response(status_code=status.HTTP_204_NO_CONTENT)"
    ),
    good=(
        "from fastapi_canon import CanonResponse, Inject, Router\n"
        "\n"
        'router = Router(prefix="/sessions/{session_id}")\n'
        "\n"
        '@router.delete("", response=CanonResponse.empty())\n'
        "async def delete_session(session_id: UUID, service: Inject[Sessions]) -> "
        "None:\n"
        "    await service.delete(session_id)"
    ),
    fix=(
        "Keep the existing empty response or declare "
        "response=CanonResponse.empty() on the decorator in place of a lone "
        "status_code=204. Annotate the handler with -> None and drop the manual "
        "return. Check that the request still returns 204 with zero body bytes. "
        "Preserve any custom headers, cookies or background tasks. Smelt offers no "
        "automatic fix."
    ),
    hint=(
        "For a bare FastAPI Canon 204, use response=CanonResponse.empty() and let "
        "the handler return None"
    ),
    smell="A handler constructs a Response solely to send an empty HTTP 204.",
    no_smell=(
        "The response carries content, headers, cookies, a media type or a "
        "background task."
    ),
    repair=(
        "Declare the empty response once on the route and annotate the handler "
        "with -> None."
    ),
    subject="{name}",
)

pack.require(
    "redundant-channel-name",
    instance_name(
        constructors=("fastapi_canon.websockets.WebSocketChannel",),
        name="channel",
        prefix_only=True,
    ),
    imports=("fastapi_canon",),
    summary="A module's only FastAPI Canon channel has a redundant prefix.",
    rationale=(
        "The declaring module already identifies the feature. Smelt checks a "
        "single direct WebSocketChannel assignment at module scope, even when "
        "sibling modules register all handlers. It resolves import aliases and "
        "skips multiple instances, local factories, composition aliases, "
        "reassignments and occupied names."
    ),
    bad=(
        "from fastapi_canon.websockets import WebSocketChannel\n"
        "\n"
        'catalog_channel = WebSocketChannel(namespace="catalog")'
    ),
    good=(
        "from fastapi_canon.websockets import WebSocketChannel\n"
        "\n"
        'channel = WebSocketChannel(namespace="catalog")'
    ),
    fix=(
        "Use channel or _channel and update imports and decorator references "
        "manually. Preserve public exports, registered tool and method names, "
        "namespaces and mounts. Use an alias at composition sites that need to "
        "distinguish multiple instances."
    ),
    hint="Name a module's sole FastAPI Canon WebSocketChannel channel or _channel",
)

pack.require(
    "redundant-server-name",
    instance_name(
        constructors=("fastapi_canon.integrations.mcp.McpServer",),
        name="server",
        prefix_only=True,
    ),
    imports=("fastapi_canon",),
    summary="A module's only FastAPI Canon server has a redundant prefix.",
    rationale=(
        "The declaring module already identifies the feature. Smelt checks a "
        "single direct McpServer assignment at module scope, even when sibling "
        "modules register all handlers. It resolves import aliases and skips "
        "multiple instances, local factories, composition aliases, reassignments "
        "and occupied names."
    ),
    bad=(
        "from fastapi_canon.integrations.mcp import McpServer\n"
        "\n"
        'catalog_server = McpServer("catalog")'
    ),
    good=(
        "from fastapi_canon.integrations.mcp import McpServer\n"
        "\n"
        'server = McpServer("catalog")'
    ),
    fix=(
        "Use server or _server and update imports and decorator references "
        "manually. Preserve public exports, registered tool and method names, "
        "namespaces and mounts. Use an alias at composition sites that need to "
        "distinguish multiple instances."
    ),
    hint="Name a module's sole FastAPI Canon McpServer server or _server",
)
