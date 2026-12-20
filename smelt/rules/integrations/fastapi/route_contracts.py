from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class MissingRouteContract(Rule):
    integration = Integration.FASTAPI
    import_roots = frozenset({"fastapi"})
    name = "fastapi/missing-route-contract"
    code = name
    category = Category.FASTAPI
    default_severity = Severity.ERROR
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A plain FastAPI route does not declare its operation_id, status_code or response_model.",
        rationale=(
            "Generated clients depend on the operation ID, success status and response schema. FastAPI normally derives the ID from the handler and route, defaults to HTTP 200 and infers the model from the return annotation. Refactoring a handler can then change its public API. "
            "This opt-in rule asks for all three arguments on HTTP method decorators and api_route on a plain fastapi.APIRouter or fastapi.FastAPI application assigned once at module scope. "
            "response_model=None explicitly disables inference. None for either other argument leaves its default in place. "
            "FastAPI Canon routers are exempt. Canon can derive an operation ID from the handler name and namespace or use a custom generator. Keep deliberate overrides such as a stable operation ID, a filtering response model or status 201. "
            "Routes outside the schema (include_in_schema=False on the route or router), decorators with a ** argument, add_api_route calls, websockets, imported routers, router factories and tests are outside scope. Smelt does not check ID uniqueness or suggest removing declarations."
        ),
        bad='from fastapi import APIRouter\n\nrouter = APIRouter(prefix="/tasks")\n\n@router.post("")\nasync def create_task(request: CreateTaskRequest) -> TaskResponse:\n    ...',
        good='from fastapi import APIRouter, status\n\nrouter = APIRouter(prefix="/tasks")\n\n@router.post(\n    "",\n    operation_id="create_task",\n    status_code=status.HTTP_201_CREATED,\n    response_model=TaskResponse,\n)\nasync def create_task(request: CreateTaskRequest) -> TaskResponse:\n    ...\n\n@router.delete(\n    "/{task_id}",\n    operation_id="delete_task",\n    status_code=status.HTTP_204_NO_CONTENT,\n    response_model=None,\n)\nasync def delete_task(task_id: TaskId) -> None:\n    ...',
        fix="Add the missing arguments to the decorator. To keep the API as it is, declare the status the route returns today, the model from the return annotation, and response_model=None where the route returns a Response or no body. A new operation_id renames the method in generated clients, so regenerate them, or declare the generated ID if it has to stay. No source is rewritten. Enable rules: {fastapi/missing-route-contract: error}.",
        canonical="Declare operation_id, status_code and response_model on published plain FastAPI routes (FastAPI Canon is exempt)",
        config=("rules", "overrides"),
        smell="Generated clients depend on an operation ID, status or schema that no one wrote down.",
        no_smell="A FastAPI Canon route or a route excluded from the published schema.",
        repair="Add the missing arguments with the values the route has today, then change them on purpose.",
        subject="{name}",
    )
