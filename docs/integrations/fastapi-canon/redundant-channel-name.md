# fastapi-canon/redundant-channel-name

A module's only FastAPI Canon channel has a redundant prefix.

- **Category:** fastapi-canon
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** Name a module's sole FastAPI Canon WebSocketChannel channel or _channel

## Why

The declaring module already identifies the feature. Smelt checks a single direct WebSocketChannel assignment at module scope, even when sibling modules register all handlers. It resolves import aliases and skips multiple instances, local factories, composition aliases, reassignments and occupied names.

## Bad

```python
from fastapi_canon.websockets import WebSocketChannel

catalog_channel = WebSocketChannel(namespace="catalog")
```

## Good

```python
from fastapi_canon.websockets import WebSocketChannel

channel = WebSocketChannel(namespace="catalog")
```

## How to fix

Use channel or _channel and update imports and decorator references manually. Preserve public exports, registered tool and method names, namespaces and mounts. Use an alias at composition sites that need to distinguish multiple instances.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain fastapi-canon/redundant-channel-name`.
