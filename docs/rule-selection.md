# Rule activation and migration

A rule runs when a `rules` entry names it or when the configuration declares
the [policy it checks](#activation-and-precedence). Each named setting records a
decision:

```yaml
rules:
  layout/definition-order: error
  visibility/prefer-private-symbol: warning
  tests/missing-outcome-check: warning
  tests/unbounded-wait: warning
  tests/missing-await-assertion: warning
```

## Families

Every rule name starts with its family. Enable an individual rule by canonical
full name. The value `on` uses its catalog severity.

Use `smelt check --select typing` or `smelt check --select ALL` to explore the
catalog. In YAML, families and `ALL` can turn rules `off` or cap the
severity of rules already enabled by an individual entry or a declared policy.
A broad severity with no enabled matching rule is a configuration error.

```yaml
rules:
  architecture/forbidden-layer-dependency: error  # Check the declared layers.
  architecture/import-cycle: on       # Enable this named rule at its catalog severity.
  architecture: warning               # Cap both to warnings.
```

Precedence within a map is `ALL`, then family, then individual rule.
Style overrides restrict broad settings to source rules. Broad settings never
touch `architecture/uncovered-source` once it is enabled.

## Layered files

Use `extends: ../smelt.base.yml` for shared, versioned policy. Each file in an
`extends` chain is its own rules layer. A later named setting can replace an
earlier setting. A broad setting can disable or cap matching rules. Use
`smelt config show --sources` for the policy origins and `rule_selectors` matches.

## Information hiding

The visibility reviews cover functions and methods (visibility/prefer-private-symbol), module constants
and type aliases (visibility/prefer-private-symbol), data attributes (visibility/prefer-private-symbol) and APIs whose only observed
consumers are tests (visibility/prefer-private-symbol and visibility/prefer-private-symbol). Enable the ones your project uses by
individual name. Explore these five together with:

```sh
smelt check --select visibility/prefer-private-symbol,visibility/prefer-private-symbol,visibility/prefer-private-symbol,visibility/prefer-private-symbol,visibility/prefer-private-symbol
```

The static checker cannot prove a rename is safe. Preserve deliberate public
interfaces and review external consumers before editing them.

## Workspace members

In a [uv workspace](configuration.md#uv-workspaces), a member's `smelt.yml` is
one more rules layer. It applies by path to the member's sources and tests:

1. the root rules layers, bases first;
2. the member's `rules`, from the innermost member that contains the file;
3. the closest `style.overrides` entry that sets the rule.

```yaml
# smelt.yml at the workspace root
rules: {complexity/duplicate-function: warning}
```

```yaml
# packages/legacy/smelt.yml
rules:
  complexity: {severity: off, reason: Migrating the legacy service.}
  complexity/duplicate-function: {severity: hint, reason: Review duplication before enforcement.}
```

Here `packages/legacy` reports only `complexity/duplicate-function`, as a hint.
Every other member keeps `complexity/duplicate-function: warning`. Within a member file, the most
specific selector wins, as in any other layer. A rule that only a member enables
stays off in the other members.

A lower member severity needs `{severity: ..., reason: "..."}`, including in
member style overrides. The winning selector supplies the reason. `on` is
compared using the catalog severity. See [reasoned member exceptions](configuration.md#reasoned-member-exceptions).

A member's `architecture` is checked by the architecture rules the root or the
member enables, for example `architecture/forbidden-layer-dependency` checks every member's
`layers`. Each local architecture rule uses the architecture of the project that
owns its target. See [member architecture](configuration.md#member-architecture).

## Activation and precedence

The catalog distinguishes three modes, independently of severity:

| Mode | Activation |
| --- | --- |
| `default` | architecture/unknown-layer, suppression/debt hygiene meta/unused-suppression–meta/resolved-debt, and missing required rule policy meta/missing-rule-policy |
| `policy` | A rule that checks a declared policy, such as architecture/forbidden-layer-dependency for `architecture.layers`; declaring the policy enables it |
| `explicit` | Every other rule; enable it with `rules` or CLI selection |

A policy describes what a rule checks, and declaring it enables that rule at
its catalog severity. A `rules` entry is needed only to change the severity or
to turn the rule off:

```yaml
architecture:
  layers:                                # enables architecture/forbidden-layer-dependency
    domain: {modules: [app.domain]}
    adapters: {modules: [app.adapters], may_depend_on: [domain]}
tests:
  layout: mirror                         # enables tests/misplaced-test
rules:
  tests/misplaced-test: warning          # report the declared layout as warnings
  # architecture/forbidden-layer-dependency: off     # would leave the layers unchecked
```

- A named entry wins over the policy, in the root `rules`, a workspace member
  or a style override. `off` keeps a declared policy unchecked, also through a
  family or `ALL`. Families and `ALL` cap the severity like for any other rule.
- An option set only in a style override, such as `navigation`, enables its
  rule in the matching packages when the rule also runs on built-in defaults.
  Other policies enable their rule for the project; the rule reports nothing
  where its policy is missing.
- Enabling a rule whose policy is required but missing is a configuration
  error, for example `architecture/forbidden-layer-dependency` without `architecture.layers`.
  `smelt explain` names each rule's policy, and `smelt rules` lists what the
  configuration enables.

Some rules have built-in defaults and run without their option, for example a
limit of 5 for complexity/excess-positional-parameters. Set under `style`, an option covers the project; a style
override covers the matching packages. A rule whose policy is required reports
nothing in packages without that policy. See
[project-wide options](structure.md#project-wide-options-and-package-overrides)
for the defaults. Use `smelt context MODULE --format json` to inspect the target's
`rule_details`. Entries show the effective severity and whether it came from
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
Package overrides use the same rule names, and the closest package entry wins;
they can disable a global rule, change severity or enable it locally. CLI ignores
apply across the run. Duplicate rule entries and conflicting settings for
the same concrete package are config errors.

`architecture/uncovered-source` (architecture/uncovered-source) is a guard. Enable it with
`rules: {architecture/uncovered-source: error}` in the root config, or for one
run with `--strict-coverage`. Once enabled it stays enabled outside a select
prefix and always reports errors. Lowering its severity, ignoring it, recording
it as debt or enabling it in a workspace member is rejected. Invalid
configuration, discovery and source-analysis errors remain fatal independently
of selection.

Debt for inactive rules or disabled packages remains unassessed. Recording and
pruning retain it; disabling checks does not mean violations were fixed. Hint-only
debt is also retained by the debt command. Changed checks compare source under
the current explicit policy on both sides.

Use `smelt init --maintainability` to write a visible selection of source/test
reviews by individual name, with optional hints commented out. Use
`smelt rules --unconfigured` to discover rules to review. Plain `init` infers architecture,
enables the rules that check the inferred policy and leaves conventions opt-in.
Both report how many rules run beyond the baseline. The complete small-project
API, package exceptions, editor setup and removed-field/name mapping are in
[configuration and migration](configuration.md). See the
[generated catalog](rules/README.md) for every rule's activation decision.
