# Level 4: The agent loop

A style guide only helps if agents follow it while they work. Smelt gives them
a check at each step:

| When | Command |
| --- | --- |
| Before writing files | `smelt context PATH [PATH ...]` |
| After an edit | `smelt check --changed` |
| When stuck | `smelt explain <rule>` |
| At commit | the staged prek hook |
| In CI | `smelt check --fail-on warning` |

## 1. Install the skill

```bash
smelt skill install   # .agents/skills/smelt
```

The skill points agents to the project's CLI for current rules and examples.
To refresh an existing installation, run `smelt skill install --force`.

## 2. Add to `AGENTS.md` or `CLAUDE.md`

```md
Before editing, run `smelt context PATH [PATH ...]` for shared conventions
and local differences. Add `--guide` for all rules or `--verbose` for architecture.
After editing, run `smelt check --changed` and address new findings.
Use `smelt explain <rule>` for the rule's intent and repair advice.
Run focused tests, stage your changes, then run `prek run --all-files`.
Inspect and stage any hook fixes, and rerun until the checks pass.
Do not disable rules or record debt just to pass a check.
```

## 3. Check related files together

```bash
smelt context src/shop/application/refunds.py src/shop/application/checkout.py
```

Smelt shows where each file belongs, then prints shared instructions once.
Local limits and test conventions stay separate. Planned paths work too.
To see every rule with its name, run
`smelt context src/shop/application/refunds.py --guide`.

## 4. After: only what the edit introduced

`smelt check --changed` compares with `HEAD`; use `--base origin/main` for a
branch. It still analyzes the whole project, so a broken caller is reported.

## 5. Commit and CI

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: smelt-staged
        name: smelt
        entry: smelt check --staged --fail-on warning
        language: python
        additional_dependencies: [smelt-cli==0.31.0]
        pass_filenames: false
        always_run: true
        require_serial: true
```

```yaml
# GitHub Actions
- uses: astral-sh/setup-uv@v7
- run: uvx --from smelt-cli==0.31.0 smelt check --format github
```

The hook checks the Git index and blocks new findings. Checks run in a
compiled native core and keep no cache ([performance](agent-workflow.md#performance)).
More options: [integrations](integrations.md).

**Next:** [Level 5: Existing codebases](05-existing-codebases.md)
