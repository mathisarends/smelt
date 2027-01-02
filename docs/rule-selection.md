# Rule activation

## Turn a rule on

```yaml
rules:
  layout/definition-order: on
  tests/unbounded-wait: on
  complexity/excess-positional-parameters: {max: 3}
```

In version 6, use `on` for defaults, `off` to disable a check, or a mapping to
enable it with parameters. A mapping also reactivates a rule disabled in a
base. Project-specific rules may need a setting, such as a base exception.

```yaml
rules:
  layout/forbidden-comment: on
  layout/forbidden-docstring: {except: [interfaces]}
  layout/import-style-convention: {style: relative, max_relative_level: 1}
  modeling/prefer-domain-exception: {base: app.errors.AppError}
  complexity/duplicate-function: off
```

Every finding of an enabled rule fails `smelt check`.

## Try a rule first

```bash
smelt check --select tests/unbounded-wait
smelt check --select visibility,tests/string-patch-target
smelt check --select ALL
```

`--select` replaces the configured selection for one run. It cannot run a rule that
`smelt.yml` sets to `off`.

## Activation and precedence

```yaml
architecture:
  layer_root: app
  layers:                     # enables architecture/forbidden-layer-dependency
    domain: []
    adapters: [domain]
  import_graph:
    cycles: [modules]         # enables architecture/import-cycle
tests:
  layout: mirror              # enables tests/misplaced-test
rules:
  tests/misplaced-test: off
```

Declaring a policy enables the rule that checks it. An explicit entry under `rules`
wins over that.

## Domains

`smelt style check` and `smelt architecture check` split the configured checks.
`--select` can try additional rules within that domain. For example, `smelt
architecture check --select api` checks package boundaries. `smelt style explain
api` lists conventions for using a public interface.

`smelt rules --format json` includes each rule's `domain`. Import queries in
project rules belong to architecture. Other project rules belong to style.

## Families

```yaml
rules:
  architecture: off
  architecture/import-cycle: on
```

A family or `ALL` can only turn rules off. A single rule wins over its family.

## Package overrides

```yaml
overrides:
  generated-api:
    match: app.api
    rules:
      complexity/excess-positional-parameters: off
```

Changes a rule for the matching packages only. If several entries match, the closest
package wins.

## Workspace members

```yaml
# packages/legacy/smelt.yml
rules:
  complexity/duplicate-function:
    state: off
    reason: Generated adapters repeat the vendor protocol.
```

A member inherits the rules of the workspace root. It needs a `reason` to turn one
off.

## Library integrations

```bash
smelt rules --all
smelt explain pytest
smelt rules --unconfigured
```

Importing a library never enables its rules. `--unconfigured` lists library rules
only for libraries that the project imports.

## Information hiding

```bash
smelt check --select visibility/prefer-private-symbol
```

Finds public names without an observed outside use. Check consumers outside the
repository before you rename one.

## Dead code

```bash
smelt check --select complexity/unused-definition
```

Finds definitions that nothing in the analyzed code uses. Keep one that a framework
loads by name with a [reasoned exception](adoption.md#silence-one-finding).
