from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class MissingRouteContract(Rule):
    name = "frameworks/missing-route-contract"
    code = name
    category = Category.FRAMEWORKS
    default_severity = Severity.ERROR
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A FastAPI route does not declare its operation_id, status_code or response_model.",
        rationale="These three arguments are the part of the OpenAPI contract that generated clients depend on. FastAPI fills in what is missing: it builds the operation_id from the function name and path, uses status 200 and reads the response model from the return annotation. A refactoring of the function can then change the public API unnoticed. This opt-in convention asks for all three on the decorator, also when response_model repeats the return annotation: the decorator states the contract, the annotation serves the type checker. It reads the HTTP method decorators and api_route on an APIRouter from fastapi or fastapi_canon, or on a FastAPI application, that is assigned once in the module body. response_model=None counts as declared, while None for the other two leaves the default in place. With FastAPI Canon, response= declares the status and content, so only operation_id is needed beside it. Routes outside the schema (include_in_schema=False on the route or its router), decorators with a ** argument, add_api_route calls, websockets, routers imported from another module, router factories and tests are outside scope. The rule does not compare response_model with the return annotation and does not check that an operation_id is unique.",
        bad='from fastapi import APIRouter\n\nrouter = APIRouter(prefix="/tasks")\n\n@router.post("")\nasync def create_task(request: CreateTaskRequest) -> TaskResponse:\n    ...',
        good='from fastapi import APIRouter, status\n\nrouter = APIRouter(prefix="/tasks")\n\n@router.post(\n    "",\n    operation_id="create_task",\n    status_code=status.HTTP_201_CREATED,\n    response_model=TaskResponse,\n)\nasync def create_task(request: CreateTaskRequest) -> TaskResponse:\n    ...\n\n@router.delete(\n    "/{task_id}",\n    operation_id="delete_task",\n    status_code=status.HTTP_204_NO_CONTENT,\n    response_model=None,\n)\nasync def delete_task(task_id: TaskId) -> None:\n    ...',
        fix="Add the missing arguments to the decorator. To keep the API as it is, declare the status the route returns today, the model from the return annotation, and response_model=None where the route returns a Response or no body. A new operation_id renames the method in generated clients, so regenerate them, or declare the generated ID if it has to stay. No source is rewritten. Enable rules: {frameworks/missing-route-contract: error}.",
        canonical="Declare operation_id, status_code and response_model on every FastAPI route",
        config=("rules", "overrides"),
        smell="Generated clients depend on an operation ID, status or schema that no one wrote down.",
        no_smell="A route that is not part of the published API; set include_in_schema=False.",
        repair="Add the missing arguments with the values the route has today, then change them on purpose.",
        subject="{name}",
    )
