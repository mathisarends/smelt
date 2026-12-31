# docs/forbidden-document

A Markdown file is not on the project's list of permitted documents.

- **Category:** docs
- **Activation:** policy — Enabled when docs.allow lists at least one file glob.
- **Automatic fix:** none; repair by hand
- **Guide:** Do not create this Markdown file; docs.allow does not permit its path
- **Smell:** IMPLEMENTATION_SUMMARY.md appears beside the README after a change.
- **No smell:** Files that match docs.allow, and documents in other formats.
- **Fix:** Check runtime use and links. Keep required files explicitly and fold useful notes into a permitted page.

## Why

Agents leave summaries, plans and reports next to the code. Nobody maintains them, and the next agent reads them as current. List the documents the project keeps in docs.allow; every other .md file is a finding. Paths are relative to the project root. README.md permits the root file. With project.workspace: uv, {member}/README.md permits one directly inside each declared, included member. It matches nothing outside a workspace. **/README.md permits one in any directory. The check compares paths and never reads the file. It skips files Git ignores, virtual environments, tool caches and paths in project.exclude. docs.markdown does not narrow it. A project adds its own pages to an inherited list with {extend: [...]}.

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

Check runtime use and links before removing a file. Move lasting guidance into a permitted page. For a required file such as a prompt the application loads, extend docs.allow with its exact path.

## Config

- `docs.allow`
- `project.exclude`
- `ignore`

Explain it in the terminal with `smelt explain docs/forbidden-document`.
