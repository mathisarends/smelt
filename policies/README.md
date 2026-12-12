# house-policy

Shared Smelt rule settings for the maintainer's Python projects. The package is
not part of the `smelt` distribution, so Smelt itself ships no preset; a
project opts in by installing it and extending its base.

Use the policy from the same release as Smelt. The development branch can
name rules that an older CLI does not recognize.

```toml
[dependency-groups]
dev = ["smelt-cli==0.23.0", "house-policy"]

[tool.uv.sources]
house-policy = { git = "https://github.com/mathisarends/smelt", tag = "v0.23.0", subdirectory = "policies" }
```

Extend it in `smelt.yml`:

```yaml
version: 2
extends: [pkg:house_policy/base.yml]
```

The base names rule severities and limits only. Each project still declares
its own project roots, layers, packages and test layout, and an entry in its
own `rules` replaces the base entry for that rule.

When upgrading, update the CLI version and policy tag together, then run
`uv lock`. The lockfile records the exact policy commit. To try unreleased
rules, install both packages from the same development revision.
