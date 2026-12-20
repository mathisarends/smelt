# docs/excess-paragraph-words

A Markdown paragraph exceeds the configured word limit.

- **Category:** docs
- **Activation:** policy — Enabled when the docs/excess-paragraph-words entry sets max, including zero.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Keep Markdown paragraphs within the configured word limit
- **Smell:** A paragraph or list item exceeds max.
- **No smell:** A paragraph at the limit passes, even across several lines.
- **Fix:** Shorten the text or turn related facts into a list, table or example.

## Why

A short page can still bury an instruction in a long paragraph. Set max to check paragraphs in all .md files or the subset selected by docs.markdown, independently of file budgets. Wrapped lines belong to one paragraph. Each paragraph in a list or quote counts once. Count whitespace-separated text including inline code and link labels. Skip headings, tables, fenced and indented code blocks, front matter and raw HTML blocks. The limit measures length only.

## Bad

```markdown
With a six-word limit, this sentence exceeds the budget.
```

## Good

```markdown
Keep paragraphs within six words.
```

## How to fix

Cut repetition. Use a list for steps, a table for comparisons or an example for a complex condition.

## Config

- `rules`
- `docs.markdown`
- `project.exclude`
- `ignore`

Explain it in the terminal with `smelt explain docs/excess-paragraph-words`.
