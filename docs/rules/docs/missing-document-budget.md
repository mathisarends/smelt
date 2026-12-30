# docs/missing-document-budget

A Markdown file has no matching word budget.

- **Category:** docs
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Give each Markdown page in scope a matching docs.prose_budgets entry
- **Smell:** A new guide falls outside all configured budgets.
- **No smell:** A matching budget covers the file even when a stricter one also matches.
- **Fix:** Add a matching limit or explain why this file should stay unlimited.

## Why

A new page can escape every per-file limit. Enable this rule explicitly to require coverage of all .md files or just those matching docs.markdown. The presence of docs.prose_budgets alone leaves this check off. Any matching budget covers the file, including a zero-word budget. An unchanged copy of the bundled skill at .agents/skills/smelt/SKILL.md needs no budget.

## Bad

```yaml
docs:
  prose_budgets: {"docs/0*.md": 800}
# docs/20-routers.md has no budget.
```

## Good

```yaml
docs:
  prose_budgets: {"docs/**/*.md": 1500, "docs/0*.md": 800}
```

## How to fix

Add a limit in docs.prose_budgets. For a deliberately unlimited file, record a reason in ignore for this rule.

## Config

- `docs.markdown`
- `docs.prose_budgets`
- `project.exclude`
- `ignore`

Explain it in the terminal with `smelt explain docs/missing-document-budget`.
