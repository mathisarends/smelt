from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferEmptyResponse(Rule):
    integration = Integration.FASTAPI_CANON
    import_roots = frozenset({"fastapi_canon"})
    name = "fastapi-canon/prefer-empty-response"
    code = name
    category = Category.FASTAPI_CANON
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A FastAPI Canon handler builds a bare Response for HTTP 204.",
        rationale=(
            "CanonResponse.empty() declares a 204 with no body. A manual Response lets the handler change the status independently of the decorator. "
            "Smelt checks a single HTTP decorator on a fastapi_canon.Router (APIRouter before 0.42) assigned once at module scope. "
            "The handler must end with its only return, a direct FastAPI or Starlette Response whose sole argument is status_code=204 or status_code=status.HTTP_204_NO_CONTENT. Import aliases count. "
            "The route may omit the contract, declare a matching status_code or use CanonResponse.empty() with its default or an explicit 204. "
            "Smelt skips mixed returns, unknown or conflicting contracts, custom response classes, extra response arguments and plain FastAPI routes."
        ),
        bad="""\
from fastapi import Response, status
from fastapi_canon import CanonResponse, Inject, Router

router = Router(prefix="/sessions/{session_id}")

@router.delete("", response=CanonResponse.empty())
async def delete_session(session_id: UUID, service: Inject[Sessions]) -> Response:
    await service.delete(session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)""",
        good="""\
from fastapi_canon import CanonResponse, Inject, Router

router = Router(prefix="/sessions/{session_id}")

@router.delete("", response=CanonResponse.empty())
async def delete_session(session_id: UUID, service: Inject[Sessions]) -> None:
    await service.delete(session_id)""",
        fix=(
            "Keep the existing empty response or declare response=CanonResponse.empty() on the decorator in place of a lone status_code=204. "
            "Annotate the handler with -> None and drop the manual return. Check that the request still returns 204 with zero body bytes. "
            "Preserve any custom headers, cookies or background tasks. Smelt offers no automatic fix."
        ),
        canonical="For a bare FastAPI Canon 204, use response=CanonResponse.empty() and let the handler return None",
        config=("rules", "overrides"),
        smell="A handler constructs a Response solely to send an empty HTTP 204.",
        no_smell="The response carries content, headers, cookies, a media type or a background task.",
        repair="Declare the empty response once on the route and annotate the handler with -> None.",
        subject="{name}",
    )
