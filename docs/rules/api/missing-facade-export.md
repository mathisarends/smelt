# api/missing-facade-export

A public implementation name has many outside importers but no package export.

- **Category:** api
- **Activation:** policy — Enabled when a package API sets min_importers_to_export.
- **Automatic fix:** none; repair by hand
- **Guide:** Export implementation names that many outside modules import from their package

## Why

A name that many modules import from an implementation path is probably part of the package's API. The rule reports a symbol once the number of distinct modules outside the package that import it reaches min_importers_to_export of the package contract. Tests count only with count_tests: true, and TYPE_CHECKING-only imports never count. architecture.canonical_exports can name the supported public export of a definition, which prevents duplicate advice for that symbol. Frequency suggests an API review, not a requirement to expand the public API, and only analyzed code is counted.

## Bad

```python
# app/browser/__init__.py is empty
# Three outside modules each use:
from app.browser.base import BrowserEvents
```

## Good

```python
# After reviewing ownership and initialization behavior:
# app/browser/__init__.py
from .base import BrowserEvents
__all__ = ['BrowserEvents']
# callers
from app.browser import BrowserEvents
```

## How to fix

Review whether the name belongs in the package API or whether callers should move. The finding lists the importers and other public export paths. It also says whether the export would close an import cycle; no-cycle-found covers explicit imports only and does not prove that initialization is safe.

## Config

- `architecture.packages`
- `architecture.canonical_exports`

Explain it in the terminal with `smelt explain api/missing-facade-export`.
