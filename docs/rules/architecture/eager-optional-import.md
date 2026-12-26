# architecture/eager-optional-import

Loading an entry module eagerly imports an optional dependency.

- **Category:** architecture
- **Activation:** policy — Enabled when architecture.optional_imports declares entry modules and optional imports.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep optional dependencies out of the startup imports of protected entry points
- **Smell:** A core entry module needs an extra even before the optional operation runs.
- **No smell:** If the dependency is mandatory, update the packaging metadata and the entry point policy together.
- **Fix:** Remove the eager re-export or defer the import until the operation runs. Smoke-test the entry point without the extra.

## Why

An optional SDK can break basic imports or CLI help even behind a permitted adapter. Declare exact local entry modules and explicit Python import roots per extra. Smelt follows unconditional module and class imports, re-exports and direct literal loader calls. A named import can also trigger a literal __getattr__ branch that imports and returns that name from __all__. Other conditionals, typing guards, fallback handling and function bodies are excluded. Implicit package initialization, calls into functions and unresolved loaders can still load dependencies. Verify a minimal installation separately.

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

Move the eager re-export out of the protected entry point or load the SDK inside the optional operation. A function can import the SDK or its eager adapter locally. The same extra declaration explains the import to architecture/forbidden-local-import. Test the entry point without the extra installed.

## Config

- `architecture.optional_imports`
- `architecture.optional_import_entries`

Explain it in the terminal with `smelt explain architecture/eager-optional-import`.
