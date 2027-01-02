# House Style

The [House Style](../smelt/policy/style.yml) is an optional set of conventions
for Python code and tests. Your project chooses its import boundaries, package
APIs and [Markdown files and word limits](configuration.md#documentation).

## Adopt the style

Start at the root of a configured project or uv workspace. For a new project,
run `smelt init` first.

```console
smelt style sync
```

This copies the bundled settings to `.smelt/style.yml`. Review the copy and
add it to `extends` in `smelt.yml` to activate it. Keep any existing bases.

```yaml
version: 6
extends: [.smelt/style.yml]
project: {root_packages: [app]}
```

Put [project choices](policy-settings.md) in `smelt.yml`. If you maintain your
own conventions, skip the sync and choose your rules directly.

## Separate import boundaries

```console
smelt architecture init
smelt architecture show
```

The optional first command moves inline boundaries and individual architecture
rules to `.smelt/architecture.yml` and adds it to `extends`. It keeps package
overrides, exceptions and rules affected by broad selectors in place. It checks
that the resolved settings stay the same before writing. Edit the new file
directly. Sync only touches the style copy.

## Check code and settings

```console
smelt style show
smelt style check
smelt architecture check
smelt check
```

The last command checks both domains. In hooks and CI, also run
`smelt style sync --check --active`. It fails if

- the copy differs from the installed version or the project does not load it
- the installed [skill](cli.md#agent-skill) or a schema line is out of date
- a setting in `smelt.yml` only repeats the House Style or a default

Each finding names its repair. Projects without the skill pass. Omit `--active`
to check only the copy.

## Upgrade

```console
uv lock --upgrade-package smelt-cli
uv run smelt style sync
uv run smelt style sync --check --active
uv run smelt check
```

Sync replaces local edits to a managed copy. Review the diff and commit it with
the lockfile. For older shared bases, [migrate first](upgrading.md).
