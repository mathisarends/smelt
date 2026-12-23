from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class RedundantRouterName(Rule):
    integration = Integration.FASTAPI
    import_roots = frozenset({"fastapi", "fastapi_canon"})
    name = "fastapi/redundant-router-name"
    code = name
    category = Category.FASTAPI
    default_severity = Severity.ERROR
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module's only FastAPI router has a name other than router.",
        rationale="The module path already says which router a module holds, so release_router in features/release/presentation/router.py repeats it at every decorator and import. This opt-in convention settles on router. It reports a fastapi.APIRouter or fastapi_canon.Router (APIRouter before fastapi-canon 0.42) that is assigned in the module body, is the only one there and decorates an endpoint of the module. The name is not compared with the path, so a name that adds information is reported as well and belongs in the file name. Leading underscores are preserved. Modules with several routers, routers that only include other routers, modules that already use the name router for something else, router factories and tests are outside scope. Aliases at the import are not reported, because two modules named router can only be told apart that way.",
        bad='# features/release/presentation/router.py\nfrom fastapi import APIRouter\n\nrelease_router = APIRouter(tags=["worker"])\n\n@release_router.post("/release")\nasync def release_worker() -> None:\n    ...',
        good='# features/release/presentation/router.py\nfrom fastapi import APIRouter\n\nrouter = APIRouter(tags=["worker"])\n\n@router.post("/release")\nasync def release_worker() -> None:\n    ...\n\n# a module that needs several routers\nfrom app.presentation.routers import changes, files\n\nROUTERS = (changes.router, files.router)',
        fix="Rename the router and update references, imports and exports. Where one module needs several routers, keep one router per module, such as routers/changes.py and routers/files.py, import these modules and use changes.router and files.router instead of aliases. If the old name says more than the module path, move that to the file name. Importing the router directly from its module avoids a re-export named router in a package initializer, which would hide a submodule of the same name. No automatic rename is performed. Enable rules: {fastapi/redundant-router-name: error}.",
        canonical="Assign a module's only FastAPI router to the name router",
        config=("rules", "overrides"),
        smell="The only router of a module is named after its feature or module instead of router.",
        no_smell="A published name that code outside the project imports; keep it with a reasoned suppression.",
        repair="Rename the router to the suggested name and update imports and exports; where several routers meet, import their modules instead of adding aliases.",
        subject="{name}",
    )
