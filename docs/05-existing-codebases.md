# Level 5: Existing codebases

Introduce a style guide to a codebase that already breaks it, without a
big-bang cleanup.

## 1. Start small

```bash
smelt init
smelt check --statistics rule   # counts per rule
```

Enable few rules first. Then list the rules you have not decided on, ordered
by how many findings each would report:

```bash
smelt rules --unconfigured --counts
```

Enable clean rules together. Fix outstanding findings before enabling each
remaining rule. For `needs policy`, declare the policy first.

The list shows library rules only for matching source or test imports.
Use `smelt rules --all` for all libraries. For automation,
`--unconfigured --counts --format json` includes every undecided rule and
reports `framework_imported` for library rules.

## 2. Decide edges, not findings

Many import findings come from a few dependencies. The text report ends with the
edges behind them, and `--format json` groups findings by `edge`, `cycle`,
`facade` and `test_move`. Settle each group once: fix the code or allow the
dependency in `smelt.yml`.

## 3. Check each change against Git

```bash
smelt check --changed
smelt check --staged
```

Use `smelt check --changed --base origin/main` for a branch review.
Run a full `smelt check` after every policy change.

## 4. Leave nothing unplaced

```yaml
rules:
  architecture/uncovered-source: on   # or run smelt check --strict-coverage
```

Every production file must then have an architecture role or a reasoned
exclusion:

```yaml
project:
  exclude:
    - {path: "src/shop/generated/**", reason: "Generated client."}
```

architecture/uncovered-source cannot be suppressed. Details:
[incremental adoption](adoption.md), [strict coverage](architecture.md#strict-policy-coverage).

**Next:** [Level 6: Scaling the policy](06-scaling-the-policy.md)
