# architecture/import-cycle

Import cycles between architecture nodes or explicitly selected concrete modules.

- **Category:** architecture
- **Activation:** explicit — Enabled when architecture.import_graph.cycles names at least one scope. Without it, enable with rules: {architecture/import-cycle: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep imports acyclic: move shared code into a module both sides can import

## Why

Cycles mean two parts can only be understood, tested and changed together. They also cause import-order bugs at runtime, unless one edge is imported only under `if TYPE_CHECKING:`; such cycles are marked `(type checking only)`. Imports that other rules already forbid (architecture/forbidden-layer-dependency, architecture/cross-feature-import, architecture/composition-root-leak) and outbound imports from declared wiring are left out. Existing features/layers/siblings scopes aggregate nodes and do not prove a connected concrete runtime module cycle. The opt-in modules scope uses exact resolved modules; its witness prefers runtime edges when a runtime cycle exists. witness_edges records each selected edge's runtime or type-checking phase. Runtime here means outside TYPE_CHECKING, including deferred imports; it does not prove eager import-time failure. type_checking_cycles: ignore excludes annotation edges from cycle analysis while other boundary checks can still include them.

## Bad

```python
# billing/application/invoices.py
from gateway.features.voice.application import calls
# voice/application/calls.py
from gateway.features.billing.application import invoices
```

## Good

```python
# voice/application/calls.py publishes an event;
# billing/application/invoices.py subscribes to it.
```

## How to fix

Break one edge of the cycle: extract the shared piece into a module both can import, invert one dependency behind an abstraction, or merge the parts. To accept one import instead, put an `ignore` comment with a reason beside it. It can be any import of the cycle, and Smelt reports the cycles that remain without it. Between packages, features or layers, every import of the edge needs the comment. A YAML `ignore` entry accepts all imports in its files.

## Config

- `architecture.import_graph.cycles`
- `architecture.import_graph.type_checking`
- `architecture.import_graph.type_checking_cycles`

Explain it in the terminal with `smelt explain architecture/import-cycle`.
