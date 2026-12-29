# Rule activation and migration

Every finding fails `smelt check`. Enable a rule with `on` or disable it
with `off`. A declared [policy](#activation-and-precedence) can also enable
its own check. Try one rule before committing to it with
`smelt check --select tests/unbounded-wait`.

```yaml
rules:
  layout/definition-order: on
  visibility/prefer-private-symbol: on
  tests/missing-outcome-check: on
  tests/unbounded-wait: on
  tests/missing-await-assertion: on
```

## Library integrations

`smelt rules` shows the core catalog and rules configured in this project.
`smelt rules --integrations` lists [built-in library rules](integrations/README.md)
and loaded [rule packs](project-rules.md#load-a-rule-pack).
`smelt rules --all` also includes the core rules and loaded project rules.
An integration groups rules for discovery. Use the same rule names in YAML
and on the command line. For example, `smelt explain pytest` lists pytest
checks, and `smelt check --select tests/missing-case-id` tries one of them.

`smelt rules --unconfigured` uses the import resolver to find external imports
in production sources for source rules and in tests and test support for test
rules. An import never enables a check. A configured rule stays in scope even
if the project has no matching import. An explicit `--select` also works before
the first import is added.

## Families

Every rule name starts with its family. A rule that only reviews code written
against one library belongs to the family of that library, such as
`fastapi/missing-route-contract` or `pydantic/prefer-secret-type`. Enable an
individual rule by canonical full name.

Use `smelt check --select typing` or `smelt check --select ALL` to explore
a family or the catalog. In YAML, families and `ALL` can only disable rules.
Name an individual rule to make an exception.

```yaml
rules:
  architecture: off
  architecture/import-cycle: on
```

Within one map, individual rules take precedence over a family. A family
takes precedence over `ALL`. The order of keys in the map does not matter.
Style overrides restrict broad settings to source rules. Broad settings never
touch `architecture/uncovered-source` once it is enabled.

## Layered files

Use `extends: ../.smelt/base.yml` for shared, versioned policy. Each file in an
`extends` chain is its own rules layer. A later named setting can replace an
earlier setting. A broad setting can disable matching rules. A rule that
a base sets stays [dormant](configuration.md#dormant-rules) until the project
declares the policy it checks. Use
`smelt config show --sources` for the policy origins and `rule_selectors` matches.

## Information hiding

Use `visibility/prefer-private-symbol` to review public functions, methods,
module constants, type aliases and attributes together. The finding distinguishes
internal use from test-only access. A local exception on a definition covers
this rule on that definition.

```sh
smelt check --select visibility/prefer-private-symbol
```

The static checker cannot prove a rename is safe. Preserve deliberate public
interfaces and review external consumers before editing them.

## Dead code

Use `complexity/unused-definition` to find functions, methods, classes,
constants and type aliases that nothing in the analyzed code uses, public or
private. It recommends deleting them. `visibility/prefer-private-symbol` leaves
these definitions to it, so one definition never gets both a rename and a
removal. Keep a definition that a framework, plugin host or outside consumer
loads by name with a reasoned exception naming that consumer.

```sh
smelt check --select complexity/unused-definition
```

## Workspace members

In a [uv workspace](configuration.md#uv-workspaces), a member can add a rule
or change an inherited rule. A member must give a reason to disable one.

```yaml
# smelt.yml at the workspace root
rules:
  complexity/duplicate-function: on
```

```yaml
# packages/legacy/smelt.yml
rules:
  complexity/duplicate-function:
    state: off
    reason: Generated adapters repeat the vendor protocol.
```

Other members still enforce `complexity/duplicate-function`. A member's own
architecture applies to its packages. See [member architecture](configuration.md#member-architecture)
and [reasoned member exceptions](configuration.md#reasoned-member-exceptions).

## Activation and precedence

`smelt rules --all` shows how a rule becomes active.

| Mode | Activation |
| --- | --- |
| `default` | Baseline checks: `architecture/unknown-layer`, `meta/unused-suppression`, `meta/missing-suppression-reason`, `meta/resolved-debt`, `meta/missing-rule-policy` and `meta/uncovered-package-facade` |
| `policy` | A rule that checks a declared policy, such as architecture/forbidden-layer-dependency for `architecture.layers`; declaring the policy enables it |
| `explicit` | Every other rule; enable it with `rules` or CLI selection |

A policy describes what its rule checks. Declaring a mirror layout enables
`tests/misplaced-test`. An explicit `off` disables the check while keeping
the layout available for test path suggestions.

```yaml
architecture:
  layers:                                # enables architecture/forbidden-layer-dependency
    domain: {modules: [app.domain]}
    adapters: {modules: [app.adapters], may_depend_on: [domain]}
tests:
  layout: mirror                         # enables tests/misplaced-test
rules:
  tests/misplaced-test: off
```

- A named entry wins over implicit activation. An explicit `off` remains in
  force when a rule is selected on the command line.
- An option set only in a style override, such as `navigation`, enables its
  rule in the matching packages when the rule also runs on built-in defaults.
  Other policies enable their rule for the project; the rule reports nothing
  where its policy is missing.
- Enabling a rule whose policy is required but missing is a configuration
  error, for example `architecture/forbidden-layer-dependency` without `architecture.layers`.
  `smelt explain` names each rule's policy, and `smelt rules --all` lists what the
  configuration enables.

Some rules have built-in defaults and run without their option, for example a
limit of 5 for complexity/excess-positional-parameters. Set under `style`, an option covers the project; a style
override covers the matching packages. A rule whose policy is required reports
nothing in packages without that policy. See
[project-wide options](structure.md#project-wide-options-and-package-overrides)
for the defaults. Use `smelt context MODULE --format json` to inspect the target's
`rule_details`. Each entry gives the effective state and whether it came from
`rules` or the catalog baseline, along with the source and reason when available.

```bash
smelt rules --format json
smelt explain visibility/prefer-private-symbol
smelt check --select visibility,tests/unbounded-wait
smelt check --select visibility/prefer-private-symbol,tests/string-patch-target
smelt check --select ALL --ignore architecture/import-cycle
```

`--select` replaces normal selection and accepts canonical names, families
and `ALL`. `--ignore` accepts the same selectors. A selected
rule with a required policy reports nothing where that policy is missing.

Project `rules.<name>: off` disables that rule even under explicit selection.
Package overrides can disable a project rule or enable it locally. The closest
package wins, followed by the pattern with more literal segments, then the
later declaration. See [package overrides](configuration.md#version-5).

Enable `architecture/uncovered-source` in root `rules` with `on` or run
`smelt check --strict-coverage`. Strict coverage remains active even for a
narrow selection. A family disable cannot turn it off. Smelt rejects attempts
to ignore it, add it to debt or change it in a workspace member. Invalid
configuration, discovery failures and source analysis errors stop the check.

Debt for inactive rules and disabled packages remains unassessed. Recording
and pruning retain those entries. A comparison checks both revisions under
the current policy.

Use `smelt init --maintainability` to write a visible selection of source/test
reviews by individual name, with other optional checks commented out. Use
`smelt rules --unconfigured` to discover rules to review. Plain `init` infers architecture. The inferred policies activate their checks
without duplicate entries in `rules`.
Both report how many rules run beyond the baseline. The complete small-project
API, package exceptions, editor setup and removed-field/name mapping are in
[configuration and migration](configuration.md). See the
[core catalog](rules/README.md) and [integrations](integrations/README.md)
for each rule's activation decision.
