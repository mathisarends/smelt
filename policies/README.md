# house-policy

Shared Smelt rule settings for the maintainer's Python projects. The package is
not part of the `smelt` distribution, so Smelt itself ships no preset; a
project opts in by installing it and extending its base.

Install it beside Smelt from this repository:

```toml
[dependency-groups]
dev = ["smelt-cli==0.23.0", "house-policy"]

[tool.uv.sources]
house-policy = { git = "https://github.com/mathisarends/smelt", subdirectory = "policies" }
```

Extend it in `smelt.yml`:

```yaml
version: 2
extends: [pkg:house_policy/base.yml]
```

The base names rule severities and limits only. Each project still declares
its own project roots, layers, packages and test layout, and an entry in its
own `rules` replaces the base entry for that rule.

`uv.lock` pins the policy to a commit. A project takes a changed base with
`uv lock --upgrade-package house-policy`, so the lockfile diff shows when its
findings can change.
