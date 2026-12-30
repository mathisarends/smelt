# Permitted documents and word budgets

Decide which Markdown files a project keeps and how long they may be.

## Permitted Markdown files

```yaml
docs:
  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/quickstart.md, "docs/guides/*.md"]
```

Every other `.md` file is an error, so an agent cannot leave an
`IMPLEMENTATION_SUMMARY.md` behind. `README.md` permits only the file in the root;
`**/README.md` permits one in every directory.

## Add pages to a shared list

```yaml
extends: [.smelt/base.yml]
docs:
  allow: {extend: [docs/quickstart.md, docs/errors.md]}
```

A plain list would replace the [inherited one](inheritance.md#adding-to-an-inherited-list).

## Document word budgets

```yaml
docs:
  prose_budgets:
    README.md: 400
    "docs/**/*.md": 300
    "**/SKILL.md": 500
```

Fenced code is free, but the words in tables count. If several patterns match, the
smallest limit wins, so an entry for one page cannot raise the limit of its folder.

## Check a page before you write it

```bash
smelt context docs/guides/new.md
```

```text
docs/guides/new.md [planned] · Budget 300 words (docs/**/*.md) · 0 used · 300 left · 1 rule
```

To limit what agents load at the start of a session, use an
[instruction budget](agent-workflow.md#budget-the-instruction-files).
