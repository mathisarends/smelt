# smelt

**Your Python style guide, enforced by code.**

Your conventions usually live in a wiki or an `AGENTS.md`. Coding agents skim
them, and reviewers write the same comment again and again. Smelt turns each
convention into a line of `smelt.yml` and checks it after an edit, at commit
time and in CI.

**The style guide in prose:**

```text
Application code must not depend on infrastructure. Use a port.
```

**The same rule in `smelt.yml`**

```yaml
architecture:
  layer_root: shop
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
```

**And what an agent sees when it breaks it:**

```text
src/shop/application/checkout.py:2:42  architecture/forbidden-layer-dependency
  application must not depend on infrastructure
    from shop.infrastructure.database import SqlOrderRepository
  Allowed: application → domain
  Repair: Move what application needs into a layer it may depend on (domain), or invert
          the dependency behind an abstraction.
```

## Why Smelt?

- **The config is the style guide.** A rule runs only when `smelt.yml` names it
  or declares the policy it checks, so the file is the complete, reviewable
  list of your conventions.
- **Architecture, tests and code style.** Layers, features, package APIs,
  mirrored tests, test quality, typing, visibility and modeling conventions.
- **Built for agents.** `--changed` and `--staged` report only what an edit
  introduced, and every finding says how to repair it.
- **Incremental adoption.** Preview the cost of each optional rule with
  `smelt rules --unconfigured --counts`.

## Get started

```bash
uv tool install smelt-cli   # Python 3.12+
smelt init                  # draft smelt.yml from your layout
smelt check                 # enforce it
```

`smelt init` writes [YAML version 5](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#upgrade-to-yaml-version-5).
Every finding from an active rule fails the check. Try a rule with
`smelt check --select <rule>` before enabling it in your project.

To share conventions across repositories, [adopt Smelt Policy](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/policy.md)
once per project. Run [Ruff separately](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/integrations.md#github-actions)
for linting and formatting.

| You want to… | Command |
| --- | --- |
| Check the project | `smelt check` |
| Check only your changes | `smelt check --changed` |
| Check the commit | `smelt check --staged` |
| See which policy applies to a file | `smelt context src/shop/application/refunds.py` |
| Browse the rules | `smelt rules` |
| Understand a finding | `smelt explain architecture/forbidden-layer-dependency` |
| Find rules you haven't decided on | `smelt rules --unconfigured --counts` |
| Install the agent skill | `smelt skill install` |

The [CLI reference](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/cli.md) lists every command.

## Enforce it at commit time

With [prek](https://prek.j178.dev/installation/), add this to
`.pre-commit-config.yaml` and run `prek install`:

```yaml
repos:
  - repo: local
    hooks:
      - id: smelt-staged
        name: smelt
        entry: smelt check --staged
        language: python
        additional_dependencies: [smelt-cli==0.41.0]
        pass_filenames: false
        always_run: true
        require_serial: true
```

Run `smelt check` in CI. See [integrations](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/integrations.md).

## Documentation

1. [First check](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/01-first-check.md)
2. [Architecture boundaries](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/02-architecture-boundaries.md)
3. [Tests that mirror the source](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/03-test-layout.md)
4. [The agent loop](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/04-agent-loop.md)
5. [Existing codebases](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/05-existing-codebases.md)
6. [Scaling the policy](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/06-scaling-the-policy.md)

Reference: [configuration](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/configuration.md), [core rules](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/rules/README.md),
[library rules](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/integrations/README.md), [project rules](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/project-rules.md),
[all docs](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/README.md), [changelog](https://github.com/mathisarends/smelt/blob/v0.41.0/CHANGELOG.md), [contributing](https://github.com/mathisarends/smelt/blob/v0.41.0/CONTRIBUTING.md).

Smelt analyzes source statically and never runs your code. Use it alongside
tests, a type checker and Ruff. See [scope and limits](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/vision.md).
