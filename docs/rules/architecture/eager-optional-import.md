# architecture/eager-optional-import

Loading an entry module eagerly imports an optional dependency.

- **Category:** architecture
- **Activation:** policy — Enabled when architecture.optional_imports declares entry modules and optional imports.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep optional dependencies out of the startup imports of protected entry points
- **Smell:** A core entry module needs an extra even before the optional operation runs.
- **No smell:** If the dependency is mandatory, update the packaging metadata and the entry point policy together.
- **Fix:** Remove the eager re-export or defer the import. For Ruff PLC0415, use TID253 for an always-lazy SDK or document the one import that needs the extra. Smoke-test the entry point without it.

## Why

An optional SDK can break basic imports or CLI help even behind a permitted adapter. Declare exact local entry modules and explicit Python import roots per extra. The shortest explicit path follows unconditional module and class imports, including re-exports and direct literal loader calls. A from-import also follows the literal __getattr__ branch that imports and returns that name, if a static __all__ lists it. Importing the package alone or another name does not. The path excludes typing guards, other conditionals, fallback handling and function bodies. Implicit package initialization, calls into functions and unresolved loaders can still load dependencies. Verify a minimal installation separately.

## Bad

```python
# app/audio.py, re-exported by app
import sounddevice

def play(data):
    sounddevice.play(data)
```

## Good

```python
# app/audio.py
def play(data):
    import sounddevice
    sounddevice.play(data)
```

## How to fix

Move the eager re-export out of the protected entry point or load the SDK inside the optional operation. Ruff PLC0415 reports local imports. For a module that must always load lazily, enable TID253 and list it in lint.flake8-tidy-imports.banned-module-level-imports. For an adapter that may import the SDK at module level, keep the exception at the deferred import with a reason naming the extra. Test the entry point without the extra installed.

## Config

- `architecture.optional_imports`
- `architecture.optional_import_entries`

Explain it in the terminal with `smelt explain architecture/eager-optional-import`.
