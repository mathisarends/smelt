# fastapi/missing-route-contract

A plain FastAPI route does not declare its operation_id, status_code or response_model.

- **Category:** fastapi
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** error
- **Automatic fix:** none; repair by hand
- **Guide:** Declare operation_id, status_code and response_model on published plain FastAPI routes (FastAPI Canon is exempt)
- **Smell:** Generated clients depend on an operation ID, status or schema that no one wrote down.
- **No smell:** A FastAPI Canon route or a route excluded from the published schema.
- **Fix:** Add the missing arguments with the values the route has today, then change them on purpose.

## Why

Generated clients depend on the operation ID, success status and response schema. FastAPI normally derives the ID from the handler and route, defaults to HTTP 200 and infers the model from the return annotation. Refactoring a handler can then change its public API. This opt-in rule asks for all three arguments on HTTP method decorators and api_route on a plain fastapi.APIRouter or fastapi.FastAPI application assigned once at module scope. response_model=None explicitly disables inference. None for either other argument leaves its default in place. FastAPI Canon routers are exempt. Canon can derive an operation ID from the handler name and namespace or use a custom generator. Keep deliberate overrides such as a stable operation ID, a filtering response model or status 201. Routes outside the schema (include_in_schema=False on the route or router), decorators with a ** argument, add_api_route calls, websockets, imported routers, router factories and tests are outside scope. Smelt does not check ID uniqueness or suggest removing declarations.

## Bad

```python
from fastapi import APIRouter

router = APIRouter(prefix="/tasks")

@router.post("")
async def create_task(request: CreateTaskRequest) -> TaskResponse:
    ...
```

## Good

```python
from fastapi import APIRouter, status

router = APIRouter(prefix="/tasks")

@router.post(
    "",
    operation_id="create_task",
    status_code=status.HTTP_201_CREATED,
    response_model=TaskResponse,
)
async def create_task(request: CreateTaskRequest) -> TaskResponse:
    ...

@router.delete(
    "/{task_id}",
    operation_id="delete_task",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_task(task_id: TaskId) -> None:
    ...
```

## How to fix

Add the missing arguments to the decorator. To keep the API as it is, declare the status the route returns today, the model from the return annotation, and response_model=None where the route returns a Response or no body. A new operation_id renames the method in generated clients, so regenerate them, or declare the generated ID if it has to stay. No source is rewritten. Enable rules: {fastapi/missing-route-contract: error}.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain fastapi/missing-route-contract`.
