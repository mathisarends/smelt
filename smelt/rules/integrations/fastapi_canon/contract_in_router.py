from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class FastapiCanonContractInRouter(Rule):
    integration = Integration.FASTAPI_CANON
    import_roots = frozenset({"fastapi_canon"})
    name = "fastapi-canon/contract-in-router"
    code = name
    category = Category.FASTAPI_CANON
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A FastAPI Canon router defines a wire model or HTTP error.",
        rationale="A router should compose its transport contract from imported definitions. In modules assigning a FastAPI Canon APIRouter at module scope, check locally defined Pydantic wire models and direct Error assignments. Aliases are recognized. Imported contracts, router factories and plain FastAPI routers are outside scope.",
        bad="from fastapi_canon import APIRouter, Error\nfrom pydantic import BaseModel\n\nrouter = APIRouter()\nclass Query(BaseModel):\n    text: str\nMISSING = Error(KeyError, status=404, code='missing')",
        good="from fastapi_canon import APIRouter\nfrom .schemas import Query\nfrom .errors import MISSING\n\nrouter = APIRouter(raises=[MISSING])",
        fix="Move wire models to schemas.py and HTTP error values to errors.py, then import those definitions into the router.",
        canonical="Keep FastAPI Canon models and public errors outside router modules",
        config=("rules", "overrides"),
        subject="{name}",
    )
