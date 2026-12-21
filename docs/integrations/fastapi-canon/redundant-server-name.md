# fastapi-canon/redundant-server-name

A module's only FastAPI Canon server has a redundant prefix.

- **Category:** fastapi-canon
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** Name a module's sole FastAPI Canon McpServer server or _server

## Why

The declaring module already identifies the feature. Smelt checks a single direct McpServer assignment at module scope, even when sibling modules register all handlers. It resolves import aliases and skips multiple instances, local factories, composition aliases, reassignments and occupied names.

## Bad

```python
from fastapi_canon.integrations.mcp import McpServer

catalog_server = McpServer("catalog")
```

## Good

```python
from fastapi_canon.integrations.mcp import McpServer

server = McpServer("catalog")
```

## How to fix

Use server or _server and update imports and decorator references manually. Preserve public exports, registered tool and method names, namespaces and mounts. Use an alias at composition sites that need to distinguish multiple instances.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain fastapi-canon/redundant-server-name`.
