# Smelt

Smelt enforces each project’s Python conventions in `smelt.yml` after edits,
at commit and in CI. Projects own their import boundaries. Only `extends` activates
the optional [House Style](policy.md).

Agents need executable checks. Use few, precise rules based on observable
facts. Explain each violation and its repair. Fix every violation of enabled
rules.

Smelt complements Ruff, type checkers and tests. It excludes plugins, project
code execution, judgments of code quality, guesses about intent or relevance,
test-existence checks and rules without measured findings in real projects.

## When a finding is disputed

- Fix a checker bug when a reproducible example contradicts the rule’s
  contract. Test a nearby case that should still be reported.
- Keep project-specific decisions in project policy or a reasoned local
  exception.
- Before adding a heuristic, show that it works across independent projects
  and describe where it stops. Multiple findings from one pattern count as
  one example.
- If a rule routinely pushes projects toward worse code, narrow its scope,
  make it opt-in or remove it.

If a request conflicts with this page, say so before you build.
