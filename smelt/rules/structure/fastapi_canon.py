from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class FastapiCanonWireModelInRouter(Rule):
    code = "FWK003"
    name = "frameworks/fastapi-canon-wire-model-in-router"
    category = Category.FRAMEWORKS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A FastAPI Canon router module defines a Pydantic wire model.",
        rationale=(
            "Keep transport schemas separate from route registration and handlers "
            "so routes can share their contracts. Smelt recognizes an APIRouter "
            "from FastAPI Canon assigned to a name at module scope, including "
            "unambiguous import aliases. It checks top-level classes with known "
            "Pydantic base classes, including through analyzed project classes and "
            "direct re-exports. Plain FastAPI routers, router factories, guarded "
            "or wildcard imports and unresolved model bases are outside its scope."
        ),
        bad=(
            "from fastapi_canon import APIRouter\n"
            "from pydantic import BaseModel\n\n"
            "router = APIRouter()\n\n"
            "class CreateUserRequest(BaseModel):\n"
            "    name: str"
        ),
        good=(
            "# schemas.py\n"
            "from pydantic import BaseModel\n\n"
            "class CreateUserRequest(BaseModel):\n"
            "    name: str\n\n"
            "# router.py\n"
            "from fastapi_canon import APIRouter\n"
            "from .schemas import CreateUserRequest\n\n"
            "router = APIRouter()"
        ),
        fix="Move the wire model into schemas.py and import it into the router.",
        canonical="Define FastAPI Canon request and response models in schemas.py",
        config=("rules", "style.overrides"),
        smell="A route module also defines the Pydantic types for its transport contract.",
        no_smell="A router imports its schemas, or has no local wire models to extract.",
        repair="Move the model to schemas.py and update its imports.",
        subject="{name}",
    )


class FastapiCanonErrorInRouter(Rule):
    code = "FWK004"
    name = "frameworks/fastapi-canon-error-in-router"
    category = Category.FRAMEWORKS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A FastAPI Canon router module defines an HTTP error value.",
        rationale=(
            "Define public transport errors once so routes can share their status "
            "and problem details. Smelt recognizes a direct assignment of a FastAPI "
            "Canon Error call in a module that assigns a FastAPI Canon APIRouter "
            "to a name at module scope. Unambiguous import aliases are supported. "
            "Imported error values, raises declarations, inline handler exceptions, "
            "router factories and plain FastAPI routers are outside its scope."
        ),
        bad=(
            "from fastapi_canon import APIRouter, Error\n"
            "from ..application import UserNotFoundError\n\n"
            'USER_NOT_FOUND = Error(UserNotFoundError, status=404, code="user_not_found")\n'
            "router = APIRouter(raises=[USER_NOT_FOUND])"
        ),
        good=(
            "# errors.py\n"
            "from fastapi_canon import Error\n"
            "from ..application import UserNotFoundError\n\n"
            'USER_NOT_FOUND = Error(UserNotFoundError, status=404, code="user_not_found")\n\n'
            "# router.py\n"
            "from fastapi_canon import APIRouter\n"
            "from .errors import USER_NOT_FOUND\n\n"
            "router = APIRouter(raises=[USER_NOT_FOUND])"
        ),
        fix="Move the error value into errors.py and import it into the router.",
        canonical="Define FastAPI Canon public transport errors in errors.py",
        config=("rules", "style.overrides"),
        smell="A route module also defines a public transport error value.",
        no_smell="A router imports the error value and uses it in its raises declaration.",
        repair="Move the error value to errors.py and update its imports.",
        subject="{name}",
    )
