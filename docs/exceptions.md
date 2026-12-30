# Exceptions

Choose the narrowest place for code that deliberately breaks a rule.

## One to three places

```python
def total(net, tax, tip, fee):  # smelt: ignore[complexity/excess-positional-parameters] -- The payment API fixes this order.
    return net + tax + tip + fee
```

Put the comment beside the code or on its own line above the statement. See
[more examples](adoption.md#silence-one-finding).

## A directory or many places

```yaml
ignore:
  - rule: complexity/excess-positional-parameters
    paths: ["src/shop/legacy/**"]
    reason: Migrating.
```

An entry also hides every later finding of its rule in these files. Use it for findings
without a line too, such as a file name or a word budget.

`modules: ["shop.legacy.**"]` selects by module name. Without `.**`, it covers only the
`__init__.py` of the package.

## A package with its own conventions

```yaml
overrides:
  legacy:
    match: shop.legacy
    rules:
      complexity/excess-positional-parameters: {max: 6}
```

This changes the policy instead of hiding findings, so it needs no reason. It works only
for packages, not for single modules or tests.

## Code that Smelt should not read

```yaml
project:
  exclude:
    "src/shop/generated/**": Generated client.
```

No rule checks these files.

## Review the exceptions

```bash
smelt check --show-coverage
```

```text
Ignored by policy:
  smelt.yml ignore[0]: 1 complexity/excess-positional-parameters in src/shop/legacy/** — Migrating.
```

A full `smelt check` reports comments and entries that hide nothing.
