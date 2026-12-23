# Working on Smelt

Check every proposal against the vision:

@VISION.md

- Before creating or moving code, run `uv run smelt context <module-or-path> --guide`.
- Read [CONTRIBUTING.md](CONTRIBUTING.md) before you change a rule, push or
  release. It lists the required checks.
- Edit original guides and rule metadata, then run
  `uv run python scripts/generate.py`. Never edit generated files.
- Do not accept debt or weaken checks merely to obtain a passing result.
