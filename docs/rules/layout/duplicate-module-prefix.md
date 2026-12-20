# layout/duplicate-module-prefix

A caller imports sibling modules with the same filename prefix.

- **Category:** layout
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Review a shared filename prefix when callers import sibling modules together

## Why

A repeated first word can name a responsibility that belongs in one module or package. Smelt groups source files in the same package by their first underscore-separated word, case-sensitively. Each name must have at least two nonempty parts. A production module other than __init__.py must directly import at least two distinct members. The import graph resolves aliases and relative imports and respects architecture.import_graph.type_checking. Tests, transitive imports, package names and dunder filenames do not count. Smelt reports one hint per package and prefix on the first participating module in lexical order. The evidence lists each caller and its imports. Shared callers alone cannot establish that the modules belong together.

## Bad

```text
app/auth/oauth_popup.py
app/auth/oauth_state_cookies.py
app/auth/router.py  (imports both)
```

## Good

```text
app/auth/oauth.py
app/auth/router.py
```

## How to fix

Drop redundant context first. Keep related definitions together in one module when practical. If they need separate files, consider a package such as oauth/popup.py and oauth/cookies.py. Check imports and public exports before moving code. No files are moved automatically.

## Config

- `rules`
- `overrides`
- `architecture.import_graph.type_checking`

Explain it in the terminal with `smelt explain layout/duplicate-module-prefix`.
