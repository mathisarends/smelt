# Level 2: Architecture boundaries

Turn "who may import what" from a diagram into enforced rules.

## Layers

```yaml
architecture:
  layer_root: shop
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
```

Each declared layer activates the dependency check. Here, `layer_root: shop`
places `shop.application.checkout` in the `application` layer. Choose the
layer names that fit your project.

## Fix architecture/forbidden-layer-dependency with a port

The application owns an interface; the composition root wires the concrete
class:

```python
# src/shop/application/ports.py
class OrderRepository(Protocol):
    def get(self, order_id: int) -> Order: ...

# src/shop/application/checkout.py
def load_order(orders: OrderRepository, order_id: int) -> Order:
    return orders.get(order_id)

# src/shop/bootstrap.py
print(load_order(SqlOrderRepository(), 1))
```

```yaml
architecture:
  composition_root: [shop.bootstrap]   # may import every layer
```

`architecture/composition-root-leak` checks that other modules do not import the root.

## Third-party packages

```yaml
architecture:
  layer_root: shop
  layers:
    domain: []
    infrastructure: [domain]
  third_party:
    everywhere: [pydantic]
    infrastructure: [httpx, sqlalchemy]
```

A layer may import only the libraries listed for it or for `everywhere`. List a
library under a [single module](architecture.md#third-party-libraries) to keep it there.
The same rule checks both layer permissions and third-party restrictions.
Declaring the layers enables `architecture/forbidden-layer-dependency`.
Turn it off only if the project does not enforce these boundaries.

```text
src/shop/domain/pricing.py:1:8 architecture/forbidden-layer-dependency  domain must not import requests (domain allows only: pydantic)
```

## Features

Name the package that holds the features. Smelt finds each layer by its name: here the
`domain` layer covers `app.features.orders.domain`, `app.features.billing.domain` and
`app.domain`.

```yaml
architecture:
  features: app.features
  layers:
    domain: []
    application: [domain]
  shared: [app.shared]             # importable everywhere, imports no feature
  cross_feature:
    default: deny
    allow:
      - "application -> application"
      - {from: orders.application, to: billing.domain}
```

Layers apply inside every feature. A forbidden feature import names the
`allow` entry that would permit it, so the decision is explicit. With many
features, declare [what each one uses and offers](architecture.md#feature-dependencies)
instead of single pairs.

## See what applies to a file

```bash
smelt context src/shop/application/refunds.py --guide
```

```text
Layer: application
Required:
  architecture/forbidden-layer-dependency  From layer application, import only domain; reach other layers through a port
```

Also useful: `architecture/import-cycle` and
`architecture/unclassified-module` for modules without a role. Details:
[architecture as code](architecture.md).

**Next:** [Level 3: Tests that mirror the source](03-test-layout.md)
