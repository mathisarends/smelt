# api/prefer-facade-import

Prefer an existing package re-export over an implementation import.

- **Category:** api
- **Activation:** policy — Enabled when style or a package override lists third_party_reexports. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** some findings carry a fix
- **Guide:** Import names through the package that re-exports them, not their implementation module

## Why

Importing names from a common package keeps callers independent of implementation paths and allows related imports to be combined. The rule reports a from-import when an ancestor __init__.py re-exports every imported name publicly, directly and under the same name, and suggests the nearest such package allowed by the caller's import rules. Production imports inside that package are excluded, while tests are checked. Conditional, star and dynamic exports are outside this check. Installed packages are checked only when style.third_party_reexports lists them.

## Bad

```python
# app/observation/__init__.py exports Observe and Snapshot
# app/client.py
from app.observation import Observe
from app.observation.models import Snapshot
```

## Good

```python
# app/client.py
from app.observation import Observe, Snapshot
# style: {third_party_reexports: [fastapi]}
from fastapi import APIRouter
```

## How to fix

Use the suggested package import and combine it with an existing import from there. Check initializer side effects and dependency cycles first. check --fix --unsafe-fixes rewrites the import.

## Config

- `rules`
- `architecture.import_graph.type_checking`
- `project.test_roots`
- `style.third_party_reexports`

Explain it in the terminal with `smelt explain api/prefer-facade-import`.
