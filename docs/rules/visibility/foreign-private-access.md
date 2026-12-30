# visibility/foreign-private-access

Production code uses a private symbol or private attribute owned by another project module.

- **Category:** visibility
- **Activation:** policy — Enabled when style or a package override sets private_attribute_boundary. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Use only your own module's private names; expose a public operation instead

## Why

A leading underscore marks a name as private to its owner. Reaching into a collaborator's private helpers, fields or methods couples the caller to implementation details. The rule reports an import or read of a module-level private name from another project module, also inside the same package. It also reports any access to a private member, such as self.log._images, when the receiver's project class is known and lives in another module. A method may use its own and inherited members. Smelt knows the class from annotations, constructors and simple aliases, and unlike Ruff SLF001 it does not report unknown receivers.

## Bad

```python
# app/client.py
from app.session import SessionLog
from .service import _normalize
def persist(log: SessionLog):
    return _normalize(log._images.retain())
```

## Good

```python
# app/client.py
from app.session import SessionLog
from .service import normalize
def persist(log: SessionLog):
    return normalize(log.retain_images())
```

## How to fix

Give a shared helper a module-public name, or move it into the module that uses it. For attributes, expose a meaningful operation on the owning class; do not merely rename or wrap internal state to silence the report. Set private_attribute_boundary under style to package to allow attribute access between modules of the same package.

## Config

- `rules`
- `style.private_attribute_boundary`
- `overrides`
- `architecture.import_graph.type_checking`

Explain it in the terminal with `smelt explain visibility/foreign-private-access`.
