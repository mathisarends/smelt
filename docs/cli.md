# Commands

Look up the command for a task. `smelt <command> --help` lists every option, and
[Reports](reports.md) shows the output formats and exit codes.

## Start a project

```bash
smelt init
smelt init --config other.yml
smelt init --member packages/new    # one member of a uv workspace
smelt init --schema-file            # editor schema for offline use
```

Drafts `smelt.yml` from the existing code. Review the inferred layers before you
rely on them.

## Check code

```bash
smelt check
smelt style check
smelt architecture check
smelt check src/app/orders
smelt check --changed --base origin/main
smelt check --staged
```

`smelt check` runs both domains. Prefix `check`, `rules` or `explain` with
`style` or `architecture` to work in one. Each uses the same `smelt.yml`.

`--changed` and `--staged` report only new findings. Without `--base`, both compare
with `HEAD`.

## Adopting one rule

```bash
smelt check --select modeling/prefer-error-name
```

```text
modeling/prefer-error-name · off
Name exception classes with an Error suffix and their module errors
  Smell:    An exception class ends in Exception, or a module or package is named
            exception or exceptions.
  No smell: A published name that code outside the project imports or catches; keep it
            with a reasoned suppression.
  Fix:      Rename to the suggested name and update imports, except clauses and exports;
            merge into an existing errors module.

3 findings · 1 file · 2 groups

Kind: class (2)
  src/app/orders/exceptions.py
    1 ParseException -> ParseError · 5 LoadException -> LoadError

Kind: module (1)
  src/app/orders/exceptions.py  exceptions -> errors

Done when this command reports no findings. Then enable it: rules: {modeling/prefer-error-name: on}
Details: smelt explain modeling/prefer-error-name · evidence per finding: --verbose
```

Runs a rule that `smelt.yml` does not enable yet. `Not evaluated` means that the
rule is set to `off` or that its policy is missing. The command then exits with 0,
although it checked nothing.

## Apply fixes

```bash
smelt check --diff --suggestions
smelt check --fix
smelt check --select idioms/fallback-on-falsy-value --fix --unsafe-fixes
```

`--fix` alone applies only safe fixes. An unsafe fix can change behavior, so preview
it with `--diff --unsafe-fixes`.

## Look up a rule

```bash
smelt rules
smelt rules --unconfigured --counts
smelt explain visibility
smelt explain visibility/prefer-private-symbol --verbose
```

`--counts` runs the undecided rules and lists those with the fewest findings first.

## See what applies to a file

```bash
smelt context src/app/orders/refund.py docs/new.md
smelt context src/app/orders/refund.py --guide
smelt context src/app/orders/refund.py --verbose
```

`--guide` prints one instruction per active rule, also for a file that does not
exist yet. `--verbose` adds the current findings.

## Inspect and migrate the configuration

```bash
smelt config show --sources
smelt config schema
smelt config migrate
smelt config migrate --write
```

`migrate` only previews the changes until you add `--write`.

## Manage shared settings and rule packs

```bash
smelt style sync
smelt style sync --check --active
smelt style show
smelt architecture init
smelt architecture show
smelt extensions build
smelt extensions sync
smelt extensions check
```

The [House Style](policy.md) is optional. Only `extends` activates the copy.
The project owns `.smelt/architecture.yml`. See also [project rules](project-rules.md).

## Agent skill

```bash
smelt skill install
smelt skill install --destination .codex/skills/smelt --force
```

Upgrading `smelt-cli` does not update an installed skill. `--force` replaces the
whole directory, including local edits.
