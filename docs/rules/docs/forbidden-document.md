# docs/forbidden-document

A Markdown file is not on the project's list of permitted documents.

- **Category:** docs
- **Activation:** policy — Enabled when docs.allow lists at least one file glob.
- **Automatic fix:** none; repair by hand
- **Guide:** Do not create this Markdown file; docs.allow does not permit its path
- **Smell:** IMPLEMENTATION_SUMMARY.md appears beside the README after a change.
- **No smell:** Files that match docs.allow, and documents in other formats.
- **Fix:** Delete the file or move its lasting content into a permitted document.

## Why

Agents leave summaries, plans and reports next to the code. Nobody maintains them, and the next agent reads them as current. List the documents the project keeps in docs.allow; every other .md file is a finding. Paths are relative to the project root, so README.md permits only the root file and **/README.md permits one in each directory. The check compares paths and never reads the file. It also sees files Git ignores, but no virtual environments, tool caches or paths in project.exclude. docs.markdown does not narrow it. A project adds its own pages to an inherited list with {extend: [...]}.

## Bad

```yaml
docs:
  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/guides/*.md]
# IMPLEMENTATION_SUMMARY.md retells the last change.
```

## Good

```yaml
docs:
  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/guides/*.md]
# docs/guides/streaming.md shows how to stream a response.
```

## How to fix

Delete the file. Move what readers still need into a permitted document, and history into the commit or pull request. Extend docs.allow only for a kind of document the project wants permanently.

## Config

- `docs.allow`
- `project.exclude`
- `ignore`

Explain it in the terminal with `smelt explain docs/forbidden-document`.
