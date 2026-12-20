# Level 5: Existing codebases

Introduce a style guide to a codebase that already breaks it, without a
big-bang cleanup.

## 1. Start small

```bash
smelt init
smelt check --statistics   # counts per rule
```

Enable few rules first. Then list the rules you have not decided on, ordered
by how many findings each would report:

```bash
smelt rules --unconfigured --counts
```

Enable the rules with no findings in one change. Adopt each other rule in its
own change: fix its findings, or record them with `smelt debt`. A rule marked
`needs policy` runs once you declare the policy it checks. The list omits library rules without a matching
external import in the relevant source or test files. Use `smelt rules --integrations`
to see them all. For automation, `--unconfigured --counts --format json` retains
all undecided rules and reports `framework_imported` for library rules.

## 2. Decide edges, not findings

Many import findings come from a few dependencies. The text report ends with the
edges behind them, and `--format json` groups findings by `edge`, `cycle`,
`facade` and `test_move`. Settle each group once: fix the code or allow the
dependency in `smelt.yml`.

## 3. Accept the rest as debt

```bash
smelt debt            # writes .smelt/debt.json and sets debt: in smelt.yml
smelt check           # now fails only on new violations
smelt debt --prune    # drop entries that were fixed (meta/resolved-debt reports them)
```

Fingerprints survive formatting and line shifts. Debt is for the past, never
for getting a new change through.

## 4. Leave nothing unplaced

```yaml
rules:
  architecture/uncovered-source: error   # or run smelt check --strict-coverage
```

Every production file must then have an architecture role or a reasoned
exclusion:

```yaml
project:
  exclude:
    - {path: "src/shop/generated/**", reason: "Generated client."}
```

architecture/uncovered-source cannot be suppressed or recorded as debt. Details:
[adoption and debt](adoption.md), [strict coverage](architecture.md#strict-policy-coverage).

**Next:** [Level 6: Scaling the policy](06-scaling-the-policy.md)
