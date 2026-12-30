<h1 align="center">Smelt</h1>

<p align="center"><strong>Statically verify code style and architecture in Python.</strong></p>

<p align="center">
  <a href="#get-started">Get started</a> &nbsp; · &nbsp;
  <a href="https://github.com/mathisarends/smelt/blob/main/docs/rules/README.md">Rule catalog</a> &nbsp; · &nbsp;
  <a href="https://github.com/mathisarends/smelt/blob/main/docs/README.md">Documentation</a>
</p>

![Smelt flags an infrastructure import in checkout.py. The developer replaces it with an interface from the domain layer.](docs/assets/smelt.svg?raw=true)

Define your conventions in `smelt.yml`. Smelt checks Python source without
running it and shows where a rule broke and how to fix it.

## Get started

```bash
uv tool install smelt-cli   # Python 3.12+
smelt init                  # Draft smelt.yml from your project layout
smelt check                 # Check the project
```

Review the generated [configuration](docs/configuration.md). Every finding
from an enabled rule fails the check.

## Architecture

Define the layers in `smelt.yml`. Here, checkout can import from `domain`,
but importing from `infrastructure` triggers the error shown above.

```yaml
architecture:
  layer_root: shop
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
```

## Code style

Pick a rule from the [catalog](docs/rules/README.md) and enable it
under `rules` in the same file.

```yaml
rules:
  idioms/fallback-on-falsy-value: on
```

[This rule](docs/rules/idioms/fallback-on-falsy-value.md) flags a fallback that
would replace a valid value like `0` with the default.

```diff
 def retry_limit(retries: int | None = None) -> int:
-    return retries or 3
+    return retries if retries is not None else 3
```

## Everyday checks

| When | Command |
| --- | --- |
| Before editing a file | `smelt context src/shop/application/checkout.py` |
| During development | `smelt check --changed` |
| Before a commit | `smelt check --staged` |
| In CI | `smelt check` |

## Guides

- [Write your first check](docs/01-first-check.md) · [Define layer boundaries](docs/02-architecture-boundaries.md) · [Check test layout](docs/03-test-layout.md)
- [Set up coding agents](docs/04-agent-loop.md) · [Configure hooks and CI](docs/integrations.md) · [Share policies](docs/06-scaling-the-policy.md)

[CLI](docs/cli.md) · [Shared policies](docs/policy.md) · [Project rules](docs/project-rules.md) · [Upgrading](docs/upgrading.md#upgrade-to-yaml-version-5) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)
