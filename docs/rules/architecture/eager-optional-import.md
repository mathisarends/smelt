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

An optional SDK can break basic imports or CLI help even behind a permitted adapter. Declare the protected entry modules and the import roots of each extra. The rule follows the unconditional module-level and class-level imports of an entry module, including re-exports, and reports the shortest path to the optional dependency. Imports in function bodies, under a condition or in fallback handling do not count. Implicit package initialization, calls into functions and unresolved loaders can still load the dependency, so verify a minimal installation separately.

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

Move the eager re-export out of the protected entry point or load the SDK inside the optional operation. If Ruff PLC0415 then reports the local import, keep the exception there with a reason naming the extra. Test the entry point without the extra installed.

## Config

- `architecture.optional_imports`
- `architecture.optional_import_entries`

Explain it in the terminal with `smelt explain architecture/eager-optional-import`.
