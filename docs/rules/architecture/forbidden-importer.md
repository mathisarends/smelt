# architecture/forbidden-importer

A module imports a library that is reserved for another module.

- **Category:** architecture
- **Activation:** policy — Enabled when architecture.third_party lists libraries for a module.
- **Automatic fix:** none; repair by hand
- **Guide:** Import a reserved library only in the module that owns it
- **Smell:** A caller bypasses the module that owns the library.
- **No smell:** If ownership changed, move the library to the new module's entry.
- **Fix:** Call the owning module or move the integration there.

## Why

A layer can contain an adapter and its clients. Only the adapter needs to know the SDK. A library listed for a module in architecture.third_party is reserved: only that module, the modules below it and layers that list the library too may import it. This also holds for shared code and the composition root. The rule covers direct production imports, including local imports and resolved literal loaders. It matches a library and everything below it by whole dotted segments. If several entries match, the most specific library decides. Code that reaches the library only through its owner needs no permission.

## Bad

```python
# app/skills/other.py
from yaml import safe_load
```

## Good

```python
# app/skills/other.py
from app.skills.files import read_document
```

## How to fix

Call the module that owns the library, or move the code that needs the library there. If every feature owns an adapter, use a module such as `app.features.*.adapter` as the key. A `*` matches one segment.

## Config

- `architecture.third_party.<module>`
- `architecture.import_graph.type_checking`

Explain it in the terminal with `smelt explain architecture/forbidden-importer`.
