from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import add_rules, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "fastapi-canon/prefer-empty-response"
OPTIONS = CheckOptions(select=(RULE,))
HEADER = """\
from fastapi import Response, status
from fastapi_canon import CanonResponse, Inject, Router

router = Router(prefix="/sessions/{session_id}")
"""
MANUAL = "return Response(status_code=204)"


def _project(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/router.py": source,
        },
    )


def _handler(body: str, *, contract: str = "", header: str = HEADER) -> str:
    return (
        f'{header}@router.delete("", {contract})\n'
        "async def delete_session() -> Response:\n"
        f"    {body}\n"
    )


def test_warns_only_when_enabled_and_keeps_the_empty_contract(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        HEADER
        + """
@router.delete("", response=CanonResponse.empty())
async def delete_session(session_id: UUID, service: Inject[Sessions]) -> Response:
    await service.delete(session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
""",
    )
    assert violations(root) == []
    add_rules(root, {RULE: "on", "fastapi/missing-route-contract": "error"})

    [finding] = violations(root)

    assert (finding.code, finding.severity.value, finding.line) == (RULE, "warning", 9)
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
    root = _project(tmp_path, _handler(MANUAL, contract=contract))

    [finding] = violations(root, OPTIONS)

    assert finding.hint is not None
    assert "response=CanonResponse.empty()" in finding.hint
    assert "-> None" in finding.hint


def test_resolves_router_contract_response_and_status_aliases(tmp_path: Path) -> None:
    root = _project(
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

    [finding] = violations(root, OPTIONS)

    assert finding.line == 10
    assert finding.hint is not None
    assert "Keep" in finding.hint


@pytest.mark.parametrize("constructor", ["Router", "APIRouter"])
def test_module_aliases_and_nested_function_returns(
    tmp_path: Path, constructor: str
) -> None:
    root = _project(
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

    assert [v.line for v in violations(root, OPTIONS)] == [12]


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
    root = _project(tmp_path, _handler(MANUAL, contract=contract))

    assert violations(root, OPTIONS) == []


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
    root = _project(tmp_path, _handler(body, contract="response=CanonResponse.empty()"))

    assert violations(root, OPTIONS) == []


@pytest.mark.parametrize(
    "source",
    [
        _handler(
            MANUAL,
            header="from fastapi import APIRouter, Response\nrouter = APIRouter()\n",
        ),
        _handler(MANUAL, header=HEADER + "router = wrap(router)\n"),
        _handler(MANUAL, header=HEADER.replace("Router(prefix", "factory(prefix")),
        _handler(MANUAL, header=HEADER.replace("fastapi import", "app.http import")),
        _handler(MANUAL).replace("@router.delete", "@router.websocket"),
        _handler(MANUAL).replace("@router.delete", "@other.get('/')\n@router.delete"),
        HEADER + '@router.delete("", response=CanonResponse.empty())\n'
        "async def delete_session() -> None:\n    await service.delete()\n",
    ],
)
def test_other_handlers_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert violations(root, OPTIONS) == []
