# Level 6: Scaling the policy

Grow the style guide beyond one project: package APIs, indirect imports, code
conventions and shared configuration.

## Package APIs

```yaml
architecture:
  packages:
    feature-shape:
      match: app.features.*
      required: [application.api, domain]
      public: [application.api]
```

`required` checks that the listed modules exist. `public` restricts external
callers to the declared entry point. See [package APIs](structure.md).

## Indirect imports

```yaml
architecture:
  import_graph:
    transitive: true
```

Now `app.domain.model → app.shared.utils → sqlalchemy` is a finding too, with
the full chain.

## Code conventions

Options live under `style` and can differ per package:

```yaml
style:
  dataclass_options: [slots]
overrides:
  legacy: {match: app.legacy, style: {dataclass_options: []}}

rules:
  complexity/excess-positional-parameters: {state: on, max: 3}
```

Browse the [rule catalog](rules/README.md) for typing, idioms, package APIs,
visibility and modeling rules.

## Path exceptions

```yaml
ignore:
  - {rule: tests/excess-patches, paths: ["tests/legacy/**"], reason: Migrating.}
```

## Shared policy

```yaml
# runtime/smelt.yml
extends: ../.smelt/base.yml
```

To reuse one policy across repositories, commit a copy of the base in each of
them. `smelt policy sync` does that for the conventions that ship with Smelt, see
[Smelt Policy](policy.md). A file can list several bases:

```yaml
extends: [../.smelt/base.yml, ../team.yml]
```

Bases apply in order, mappings merge, lists replace. `smelt config show
--sources` shows where each value came from and which inherited entries a list
drops. See [shared local policy](configuration.md#shared-local-policy).

## uv workspaces

```yaml
# smelt.yml at the workspace root
project: {workspace: uv}
architecture:
  members:
    "services/*": {may_depend_on: ["packages/*"]}
    "packages/*": {may_depend_on: []}
```

Members can add their own `smelt.yml`. [Give a reason](configuration.md#reasoned-member-exceptions)
when disabling a rule inherited from the workspace.

## Reference

[Configuration](configuration.md) · [Rule activation](rule-selection.md) ·
[Commands](cli.md) · [Reports](reports.md) · [Rule catalog](rules/README.md)
