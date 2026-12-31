# Smelt Policy

Share one [base configuration](../smelt/policy/base.yml) between projects. Each
repository commits a copy and [adds its own settings](policy-settings.md).

## Adopt

```console
uv add --dev smelt-cli
uv run smelt init
uv run smelt policy sync
```

```yaml
# smelt.yml
version: 6
extends: [.smelt/base.yml]
```

`sync` writes `.smelt/base.yml` but does not extend it for you. In a uv workspace,
run the commands at the root.

## Review what the project adds

```console
uv run smelt policy show
```

Lists the project's settings and marks
[redundant ones](policy-settings.md#redundant-settings).

## CI and hooks

```yaml
- run: uv sync --locked
- run: uv run --frozen smelt policy check --active
- if: ${{ !cancelled() }}
  run: uv run --frozen smelt check --format github
```

`policy check` compares the base, the schema URLs and an
[installed skill](cli.md#agent-skill) with the Smelt release. `--active` also fails
if `smelt.yml` does not extend the base.

It also fails on [redundant settings](policy-settings.md#redundant-settings) and
lists them. A new base can make a project entry redundant, so delete such entries
together with the upgrade.

## Isolated tools

```console
uvx --from "smelt-cli==$SMELT_VERSION" smelt policy check --active
uvx --from "smelt-cli==$SMELT_VERSION" smelt check
```

Keeps Smelt out of the project's lockfile. Use the same version for `sync` and the
[commit hook](integrations.md#prek-hooks).

## Upgrade

```console
uv lock --upgrade-package smelt-cli
uv run smelt policy sync
uv run smelt policy check --active
uv run smelt check
```

Upgrading the package alone leaves the committed copy unchanged. Commit the new
base together with the lockfile.

## Moving existing copies

```console
mkdir .smelt
git mv smelt.base.yml .smelt/base.yml
```

Change `extends` to the new path afterwards. A `smelt.base.yml` at the root also
keeps working, and `sync` updates it in place.
