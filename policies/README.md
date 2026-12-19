# house-policy

Shared Smelt conventions and rule settings for the maintainer's Python projects. The package is
not part of the `smelt` distribution, so Smelt itself ships no preset; a
project opts in by installing it and extending its base.

Use the policy from the same release as Smelt. The development branch can
name rules that an older CLI does not recognize.

```toml
[dependency-groups]
dev = ["smelt-cli==0.27.0", "house-policy"]

[tool.uv.sources]
house-policy = { git = "https://github.com/mathisarends/smelt", tag = "v0.27.0", subdirectory = "policies" }
```

Extend it in `smelt.yml`:

```yaml
version: 3
extends: [pkg:house_policy/base.yml]
```

The base sets the comment conventions below, rule severities and limits. Each
project still declares its own project roots, layers, packages and test layout,
and an entry in its own `style` or `rules` replaces the base entry.

## Comments and docstrings

| Kept | Reported |
| --- | --- |
| License headers, shebang and encoding lines | Every other `#` comment, also in interfaces |
| Tool directives such as `# type: ignore[...]`, suppressions with their reason | Links and issue references |
| Docstrings of Protocols, abstract classes and their abstract methods | Every other docstring, module docstrings included |

For Pydantic inputs, put editor help in `Field(description=...)`. Use
`ConfigDict(json_schema_extra={"description": ...})` for a description of
the whole object. Neither requires a docstring exception.

A CLI that prints its module `__doc__` needs an exception for that file:

```yaml
ignore:
  - rule: layout/module-docstring-convention
    paths: [app/cli.py]
    reason: argparse prints the module docstring as help.
```

## Broad exception handlers

The base does not ask for a comment at a broad `except`: a comment does not make
a swallowed error visible. Enable Ruff's `BLE001` in each project instead. It
reports `except Exception` unless the handler raises again or logs the traceback.

```toml
[tool.ruff.lint]
extend-select = ["BLE001"]
```

## Upgrade

When upgrading, update the CLI version and policy tag together, then run
`uv lock`. The lockfile records the exact policy commit. To try unreleased
rules, install both packages from the same development revision.
