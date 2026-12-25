# Smelt

## What it is

Smelt enforces the Python style guide in `smelt.yml` after edits, at commit
time and in CI.

## What it stands for

- Agents write the code, so conventions must be checks, not prose.
- If a project enables a rule, every violation must be fixed.
- Facts over judgment: imports, positions, fixed forms, configured limits.
- Every finding says what broke and how to repair it.
- Few, precise rules. A rule that provokes worse code goes.

## What it is not

- A replacement for Ruff, a type checker or tests.
- An AI reviewer that judges whether code is good.
- An opinion. Each project decides its own conventions.

## What we do not implement

- Conventions enabled by upgrades. Only `extends` activates bundled
  [policies](policies/README.md).
- Plugins, or anything that runs project code.
- Rules that only check whether a test exists.
- Guesses about meaning or relevance, by heuristic or LLM.
- Rules without measured hits on real projects.

If a request conflicts with this page, say so before you build.
