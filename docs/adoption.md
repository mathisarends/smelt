# Adopt Smelt in an existing project

Introduce checks step by step in a codebase that already has findings.

## Choose the next rule

```bash
smelt check --statistics rule
smelt rules --unconfigured --counts
```

The second command runs the rules you have not decided on. Enable those without
findings first.

## Check a change against Git

```bash
smelt check --changed
smelt check --staged
smelt check --changed --base origin/main
```

Reports only findings that the change adds. Both sides use the current policy, so run
a full `smelt check` after you change `smelt.yml`.

## Settle a dependency once

```text
Repeated dependency edges (often one decision or fix each; JSON "edge"):
  4x architecture/forbidden-layer-dependency domain -> api
```

`smelt check` ends with the edges behind several findings. Fix the code, or allow the
dependency in `smelt.yml`.

## Group findings in JSON

```bash
smelt check --format json
```

```json
{
  "groups": [
    {
      "kind": "edge",
      "key": "architecture/forbidden-layer-dependency domain -> api",
      "count": 4,
      "rules": ["architecture/forbidden-layer-dependency"],
      "violations": ["05edd07b4256", "d79dfe6d9dc4", "b6b9a86ec728", "fef6d6b2a9eb"],
      "direct": 4,
      "transitive": 0
    }
  ]
}
```

`violations` holds the `id` of each finding. A group adds no findings of its own.

## Silence one finding

```python
from gateway.infra.sql import Repo  # smelt: ignore[architecture/forbidden-layer-dependency] -- migration tracked in #123
```

Give one full rule name and a reason. The comment covers its whole statement, but a
comment on a function signature does not cover the body.
[Where an exception belongs](configuration.md#where-an-exception-belongs) says when
to use the YAML policy instead.

## Silence the statement below

```python
# smelt: ignore[complexity/excess-positional-parameters] -- Python supplies all five import arguments positionally.
@functools.wraps(original)
def _import(name, globals_=None, locals_=None, fromlist=(), level=0):
    ...
```

Put the comment on its own line when the reason does not fit beside the code. Before
a decorator it also covers the header of the decorated definition. A blank line after
the comment ends its effect.

## Exempt files

```yaml
ignore:
  - rule: tests/excess-patches
    paths: ["tests/legacy/**"]
    reason: Migrating.
```

Paths are relative to the project.
