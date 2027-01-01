<h1 align="center">Smelt</h1>

<p align="center"><strong>Statically verify code style and architecture in Python.</strong></p>

<p align="center">
  <a href="#get-started">Get started</a> &nbsp; · &nbsp;
  <a href="https://github.com/mathisarends/smelt/blob/main/docs/rules/README.md">Rule catalog</a> &nbsp; · &nbsp;
  <a href="https://github.com/mathisarends/smelt/blob/main/docs/README.md">Documentation</a>
</p>

![Smelt flags an infrastructure import in checkout.py. The developer replaces it with an interface from the domain layer.](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/assets/smelt.svg?raw=true)

Define your conventions in `smelt.yml`. Smelt checks Python source without
running it and shows where a rule broke and how to fix it.

## Get started

```bash
uv tool install smelt-cli   # Python 3.12+
smelt init                  # Draft smelt.yml from your project layout
smelt check                 # Check the project
```

Review the generated [configuration](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/configuration.md). Every finding
from an enabled rule fails the check. Run `smelt style check` or
`smelt architecture check` to focus on one domain.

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

Run `smelt architecture init` to move these settings into a project-owned
`.smelt/architecture.yml`.

## Code style

Pick a rule from the [catalog](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/rules/README.md) and enable it
under `rules` in `smelt.yml`. You can also opt into the
[House Style](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/policy.md) to share conventions across projects.

```yaml
rules:
  idioms/fallback-on-falsy-value: on
```

[This rule](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/rules/idioms/fallback-on-falsy-value.md) flags a fallback that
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

[Agents, hooks and CI](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/integrations.md) | [All guides](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/README.md) |
[Upgrading](https://github.com/mathisarends/smelt/blob/v0.43.0/docs/upgrading.md#upgrading-smelt) | [Changelog](https://github.com/mathisarends/smelt/blob/v0.43.0/CHANGELOG.md)
