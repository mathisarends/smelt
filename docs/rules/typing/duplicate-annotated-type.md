# typing/duplicate-annotated-type

Three or more functions repeat the same inline Annotated parameter contract.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Review identical Annotated parameter contracts repeated across functions

## Why

Repeated bounds, patterns and aliases can drift. This opt-in hint compares the base type and all ordered metadata structurally in one module, ignoring formatting. It resolves typing and typing_extensions imports, skips overload declarations and counts each function once. Existing type aliases, shadowed wrappers and repeated parameters of one function stay quiet. Identical constraints alone cannot establish shared meaning.

## Bad

```python
def read(slug: Annotated[str, Path(min_length=1)]): ...
def update(slug: Annotated[str, Path(min_length=1)]): ...
def remove(slug: Annotated[str, Path(min_length=1)]): ...
```

## Good

```python
type _Slug = Annotated[str, Path(min_length=1)]

def read(slug: _Slug): ...
def update(slug: _Slug): ...
def remove(slug: _Slug): ...
```

## How to fix

If the parameters should evolve together, define a module-local alias. Check evaluation timing and whether sharing one metadata object affects runtime behavior. Keep unrelated inputs independent.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/duplicate-annotated-type`.
