# docs/excess-document-words

A document exceeds the word budget set for its path.

- **Category:** docs
- **Activation:** policy — Enabled when docs.prose_budgets sets at least one file glob and word limit.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep each document within the word budget for its path
- **Smell:** A short guide has grown past its configured limit.
- **No smell:** Documents with no matching budget or at the limit pass.
- **Fix:** Cut repetition first. Link to an existing reference for detail.

## Why

A short entry point lets readers find the guidance they need. Set a limit for each kind of document in docs.prose_budgets. Paths are relative to the project root. * matches within a path segment and **/ matches zero or more directories. The lowest matching limit applies once per file. Smelt counts whitespace-separated words in the file itself, including headings and front matter. Code blocks in .md files do not count, so examples stay free. A table counts the words in its cells. It does not follow links or @imports. Use docs/excess-instruction-words to budget imported instructions separately. Changed checks track each started block of 50 excess words. An unchanged copy of the bundled skill at .agents/skills/smelt/SKILL.md is exempt.

## Bad

```yaml
docs:
  prose_budgets:
    "**/SKILL.md": 500
# A 1,600-word skill repeats the rule catalog.
```

## Good

```yaml
docs:
  prose_budgets:
    "**/SKILL.md": 500
# A 100-word skill points agents to smelt rules.
```

## How to fix

Cut repetition first and keep the examples. Link to a focused reference when readers need the detail.

## Config

- `docs.prose_budgets`
- `project.exclude`
- `ignore`

Explain it in the terminal with `smelt explain docs/excess-document-words`.
