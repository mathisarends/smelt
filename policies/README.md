# house-policy

Shared Smelt rule settings for the maintainer's Python projects. The package is
not part of the `smelt` distribution, so Smelt itself ships no preset; a
project opts in by installing it and extending its base.

Use the policy from the same release as Smelt. The development branch can
name rules that an older CLI does not recognize.

```toml
[dependency-groups]
dev = ["smelt-cli==0.25.0", "house-policy"]

[tool.uv.sources]
house-policy = { git = "https://github.com/mathisarends/smelt", tag = "v0.25.0", subdirectory = "policies" }
```

Extend it in `smelt.yml`:

```yaml
version: 3
extends: [pkg:house_policy/base.yml]
```

The base names rule severities, limits and the module docstring convention.
Each project still declares its own project roots, layers, packages and test
layout, and an entry in its own `rules` or `style` replaces the base entry.

When upgrading, update the CLI version and policy tag together, then run
`uv lock`. The lockfile records the exact policy commit. To try unreleased
rules, install both packages from the same development revision.
