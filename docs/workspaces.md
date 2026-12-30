# uv workspaces

Smelt checks a uv workspace as one project with one import graph. A function in
`packages/core` that only `services/api` calls therefore counts as used.

## Workspace root

```yaml
# smelt.yml
version: 5
project:
  workspace: uv
  source_roots: [src]
  test_roots: [tests]
style:
  future_annotations: when-needed
rules:
  complexity/excess-positional-parameters: {max: 3}
```

Smelt reads the members from `pyproject.toml`. The roots apply inside every member, and
tests at the workspace root count too.

## Boundaries between members

```yaml
# smelt.yml
architecture:
  members:
    "services/*": {may_depend_on: ["packages/*"]}
    "packages/*": {may_depend_on: []}
```

A member that matches no key may import every other member.

## One package layout

```yaml
# smelt.yml
project:
  workspace: uv
  workspace_layout: src
```

Expects `services/backend/src/backend/`. With `flat`, it is
`services/backend/backend/`.

## Architecture of a member

```yaml
# services/api/smelt.yml
architecture:
  layer_root: api
  layers:
    domain: []
    application: [domain]
  third_party:
    application: [httpx]
ignore:
  - rule: tests/excess-patches
    paths: ["tests/legacy/**"]
    reason: Migrating.
```

Members inherit `style` and `rules` from the root, but not its layers. Paths in this
file are relative to the member.

## Reasoned member exceptions

```yaml
# packages/legacy/smelt.yml
style:
  future_annotations:
    value: allow
    reason: The legacy API reads annotations at runtime.
rules:
  complexity/duplicate-function:
    state: off
    reason: Generated adapters repeat the vendor protocol.
  complexity/excess-positional-parameters: {max: 5}
```

A member needs a reason to turn off an inherited rule or to change an inherited
`style` value. A different `max` needs none.

## Check one member

```bash
cd services/api && smelt check
smelt check --config services/api/smelt.yml
```

Reports only the findings of this member. Run `smelt check` at the root for all.

## Draft the files

```bash
smelt init
smelt init --member packages/new
```

At the workspace root, `smelt init` writes the root file and one file per member.
