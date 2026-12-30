# Agent workflow

Let a coding agent check its own work before a commit. [Agents, hooks and
CI](integrations.md) shows the setup.

## Check while working

```bash
smelt check --changed
smelt explain complexity/unused-definition
git add src/app/orders
smelt check --staged
```

`--staged` reads the Git index, so an unstaged repair does not count.

## Budget the instruction files

```yaml
rules:
  docs/excess-instruction-words: {max: 500}
```

Limits the words that `AGENTS.md` and `CLAUDE.md` load into every session. Imported
Markdown files [count too](rules/docs/excess-instruction-words.md).

## Keep a deliberate public API

```python
class Plugin:
    def on_event(self, event):  # smelt: ignore[visibility/prefer-private-symbol] -- Public callback invoked by plugin hosts.
        ...
```

Name the outside consumer in the reason. A comment without a reason is a finding of
its own.

## Declare several public names

```yaml
architecture:
  packages:
    sdk:
      match: app
      public_symbols:
        - names: [testing.light, testing.numeric, testing.Builder.build]
          reason: Tests in other repositories build devices with these helpers.
```

Names are relative to the matched package. With `visibility/prefer-private-symbol`
enabled, a full check fails if a declared name does not exist.

## Performance

```bash
smelt check --staged
```

Every run analyzes the project afresh. There is no cache to delete or ignore.
