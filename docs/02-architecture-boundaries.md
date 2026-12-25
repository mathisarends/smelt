# Level 2: Architecture boundaries

Turn "who may import what" from a diagram into enforced rules.

## Layers

```yaml
architecture:
  layers:
    domain: {root_path: domain, may_depend_on: []}
    application: {root_path: application, may_depend_on: [domain]}
    infrastructure: {root_path: infrastructure, may_depend_on: [domain, application]}
```

Each declared layer activates the dependency check. Here, `root_path: application`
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
  layers:
    domain:
      root_path: domain
      may_depend_on: []
      third_party: {default: deny, allow: [pydantic]}
```

The same rule checks both layer permissions and third-party restrictions.
Declaring the layers enables `architecture/forbidden-layer-dependency`.
Turn it off only if the project does not enforce these boundaries.

```text
src/shop/domain/pricing.py:1:8 architecture/forbidden-layer-dependency  domain must not import requests (domain allows only: pydantic)
```

## Features

For a project organized by feature, use `feature_path` in place of
`root_path` on each layer. For example, `feature_path: domain` matches
both `app.features.orders.domain` and `app.features.billing.domain`.

```yaml
architecture:
  features: {root: app.features}   # every child package is a feature
  layers:
    domain: {feature_path: domain, may_depend_on: []}
    application: {feature_path: application, may_depend_on: [domain]}
  shared: [app.shared]             # importable everywhere, imports no feature
  cross_feature:
    default: deny
    allow:
      - "application -> application"
      - {from: orders.application, to: billing.domain}
```

Layers apply inside every feature. A forbidden feature import names the
`allow` entry that would permit it, so the decision is explicit.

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
