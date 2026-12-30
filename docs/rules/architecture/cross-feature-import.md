# architecture/cross-feature-import

A feature imports another feature without permission.

- **Category:** architecture
- **Activation:** policy — Enabled when architecture.features defines feature boundaries.
- **Automatic fix:** none; repair by hand
- **Guide:** Import another feature only through an allowed cross-feature relationship

## Why

Features are independent slices. Direct imports between them couple release cycles and make it impossible to reason about one feature in isolation. Declare the features each one uses in cross_feature.dependencies and the layers each one offers in cross_feature.exposes, or list exact layer pairs in cross_feature.allow. With architecture.import_graph.transitive, the policy also applies to all reachable feature modules, with a shortest import chain as evidence.

## Bad

```python
# billing/infra/charges.py
from gateway.features.voice.infra.sql import CallLog
```

## Good

```python
# billing/application/charges.py
from gateway.features.voice.application.api import CallSummaryQuery
```

## How to fix

Import a layer the other feature exposes, declare an intended relationship explicitly (`dependencies: {orders: [billing]}` with `exposes: {billing: [application]}`, or `allow: [{from: orders.application, to: billing.application}]`), move the shared concept into a `shared` package, or merge the features.

## Config

- `architecture.cross_feature.default`
- `architecture.cross_feature.dependencies`
- `architecture.cross_feature.exposes`
- `architecture.cross_feature.allow`
- `architecture.import_graph.transitive`
- `architecture.import_graph.type_checking`

Explain it in the terminal with `smelt explain architecture/cross-feature-import`.
