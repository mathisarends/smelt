# Upgrading Smelt

## Upgrade from 0.40 to 0.41

Use a clean checkout. Smelt 0.41 reads YAML version 5 only. For versions 1
through 4, first preview `uvx --from smelt-cli==0.40.0 smelt config migrate` and
apply it with `--write`. The same pinned command accepts `--review-v3` for
version 2 and `--review-v5` for versions 3 and 4.

1. If the project configures `debt`, use 0.40 to review the baseline with
   `smelt debt --show --format json` and all outstanding findings with
   `smelt check --no-debt`. Then remove the `debt` key from every base,
   project and member. Do not copy findings into blanket ignores.
2. Pin `smelt-cli==0.41.0` in your project, [hooks and CI](integrations.md),
   update the lockfile and replace the commands in the table below.
3. If you use Smelt Policy or name a FastAPI, FastAPI Canon or Dishka check,
   [load the rule packs](#move-library-checks-to-project-rules). Then run
   `smelt extensions sync` and `smelt policy sync`.
4. Preview `smelt config migrate` and apply it with `--write`. It
   [splits inline layer settings](#split-inline-layer-settings),
   [lists libraries by importer](#list-libraries-by-importer) and updates rule
   selectors. It stops for the few settings that need a decision.
5. Run `smelt check`. A package named like a layer may show new findings.
   Refresh a project skill with `smelt skill install --force`.

Full checks show all findings. Use `--changed` or `--staged` to compare against
Git. JSON report v4 retains `summary.in_debt` as zero.

| Previous use | Current use |
| --- | --- |
| `smelt debt`, `--show`, `--prune` | Remove these steps. Fix the findings. |
| `check --no-cache`, `check --no-debt` | Drop the flags. |
| `check --ignore` | Run the configured policy. Use `--select` for a focused investigation. |
| `check --no-color` | Set `NO_COLOR=1`. |
| `check --statistics` or `--statistics --by rule` | `check --statistics rule` |
| `check --statistics --by member` | `check --statistics member` |
| `init --maintainability` | `init`, then review `rules --unconfigured --counts`. |
| `rules --integrations` | `rules --all` or `explain pytest` for one library. |
| `smelt version` | `smelt --version`. The JSON build hashes are retired. Compare the installed executable and package resources directly if needed. |

## Split inline layer settings

Run `smelt config migrate` and review the diff before `smelt config migrate --write`.
The file still uses `version: 5`. Each old `may_depend_on` list becomes the layer
row itself. Missing lists become `[]` unless a base supplies the row.
The migration moves `modules` to `architecture.layer_modules`. It keeps
`feature_path` and `root_path` in `feature_paths` and `root_paths` when they
differ from the layer name.

Layers are now [found by name](architecture.md#layer-placement-and-permissions), in
every feature and directly beside the features root. A package such as `app.domain`
that was unclassified before gets the rules of `domain`. Review
`smelt config show --sources` and run `smelt check --strict-coverage`.

## List libraries by importer

[`architecture.third_party`](architecture.md#third-party-libraries) now says who may
import which library. It replaces `default_third_party`, `importers`,
`{allow: [...]}` and `{default: deny}`. `smelt config migrate --write` rewrites them:

```yaml
# Before
architecture:
  default_third_party: deny
  features: {root: app.features}
  importers:
    jwt: {only: [app.features.auth.infrastructure.jwt]}
  layers:
    domain:
      path: domain
      third_party: {allow: [pydantic]}
    infrastructure:
      path: infrastructure
      may_depend_on: [domain]
      third_party: {allow: [httpx, jwt, pydantic]}

# After
architecture:
  features: app.features
  layers:
    domain: []
    infrastructure: [domain]
  third_party:
    everywhere: [pydantic]
    infrastructure: [httpx]
    app.features.auth.infrastructure.jwt: [jwt]
```

Two settings need a decision first, and the migration names them:

- An `importers` entry for a package of your own. Limit its callers with
  [`public_by_consumer`](architecture.md#restrict-entry-points-by-consumer).
- A `deny` list. List the libraries the layer may import, or write `any`.

Some checks change:

- A module entry also covers the modules below it. `only` named a single module
  unless it ended in `.**`.
- When whole layers owned a library, it stays in their lists only. Modules outside the
  layers may then import it. Add an entry for a module to reserve it again.
- An entry of a workspace root moves to the member that owns the module, and holds there.
- A layer no longer needs permission for a library it reaches through a module that may
  import it. This was `indirect: allow`. Expect fewer findings with
  `import_graph.transitive: true`.
- A `reason` becomes a YAML comment.

In JSON, `smelt context` returns `reserved_libraries` instead of `importers`, and
`coverage.third_party` contains the declared map.

## Move library checks to project rules

Since 0.41, FastAPI, FastAPI Canon and Dishka checks are
[optional packs](project-rules.md#load-a-rule-pack). Their rule IDs stay
the same. An old configuration that names one of them needs its pack.
Syncing Smelt Policy removes five checks from the shared base. To keep
all five, merge these entries into the root settings before updating the
base. Preserve any project-specific overrides and local extension files.

```yaml
extensions:
  - package:smelt-cli/fastapi
  - package:smelt-cli/fastapi-canon
  - package:smelt-cli/dishka
rules:
  dishka/redundant-provider: on
  fastapi-canon/contract-in-router: on
  fastapi-canon/prefer-empty-response: on
  fastapi/missing-route-contract: on
  fastapi/redundant-router-name: on
```

Run `smelt extensions sync`, then `smelt policy sync` if you use the
managed base. Run `smelt extensions check` and a full `smelt check`.
Commit the snapshots with the policy changes. Projects that only rely on
handler or injection exemptions in structure checks should still load the
corresponding pack. Keep the compatibility pack for projects using
`fastapi-canon/redundant-channel-name` or `fastapi-canon/redundant-server-name`
unless the library ships those checks. Pydantic remains built in.

## Upgrade from 0.39 to 0.40

Keep YAML version 5. Pin `smelt-cli==0.40.0` in your project,
[hooks and CI](integrations.md) and update the lockfile.

1. If you use Smelt Policy, run `smelt policy sync` and
   `smelt policy check --active`. The updated base enables
   [a limit of 10 statements per branch](rules/complexity/excess-branch-statements.md).
   Review longer branches before switching CI. If you keep a project skill,
   save local edits and refresh it with `smelt skill install --force`.
2. Run `smelt check` from the project root. If you enabled either optional
   [layout rule](structure.md), review classes that call `super()` and helpers
   with quoted annotations. Small classes used in a single test can now stay
   local under the [nested class rule](rules/layout/forbidden-nested-class.md).

The new [import and call selectors](project-rules.md#check-direct-imports)
and [consumer restrictions](architecture.md#restrict-entry-points-by-consumer)
apply only when configured.

## Upgrade from 0.38 to 0.39

Keep YAML version 5. Pin `smelt-cli==0.39.0` in your project,
[hooks and CI](integrations.md) and update the lockfile.

1. If you use Smelt Policy, run `smelt policy sync`. If you keep a project
   skill, save local edits and refresh it with `smelt skill install --force`.
   Verify the managed base with `smelt policy check --active`.
2. Run `smelt check` from the project root. With or without Smelt Policy,
   listing files in `extensions` activates four [scope checks](project-rules.md#catch-stale-scopes).
   A class requirement can now fail after the last matching class is renamed.
   Update the selector or retire the obsolete requirement. Changed, staged
   and path-limited checks skip this audit.

The shared base leaves both new layout rules off. Try them individually
with `smelt check --select layout/forbidden-nested-class` and
`smelt check --select layout/misplaced-local-helper` before enabling them.

## Upgrade from 0.37 to 0.38

Keep YAML version 5. Update the CLI, hooks and CI together. A 0.37 policy
copy contains rules that 0.38 no longer accepts.

1. Pin `smelt-cli==0.38.0`. If you used `smelt-cli[policy]`, install Ruff
   directly at its locked version. Update the lockfile, keep your Ruff files
   and [replace `smelt verify` with separate checks](#run-ruff-separately).
2. If you use Smelt Policy, run `smelt policy sync` **before** migration.
   Review the [four conventions that now require opt-in](policy-settings.md#package-apis-and-type-aliases)
   and the new limit of four terms per condition. If you keep a project
   skill, save local edits and refresh it with `smelt skill install --force`.
3. Preview `smelt config migrate`, then run `smelt config migrate --write`.
   It removes [`idioms/prefer-callable-instance`](#remove-idiomsprefer-callable-instance)
   and [`pydantic/forbidden-settings-default`](#remove-pydanticforbidden-settings-default)
   and [splits `complexity/inline-call-argument`](#split-the-inline-call-argument-rule).
   Update scripts, recorded debt and inline comments that name the split rule.
4. Preview obsolete inline exceptions with
   `smelt check --select meta/unused-suppression --diff`. After review,
   replace `--diff` with `--fix` to remove them. Run `smelt check --show-coverage`
   to find unused YAML exceptions too. If only one path in an entry is
   unused, remove that path and keep the others.
5. Run `smelt policy check --active` for a managed base, then `smelt check`
   from the project root. Run your Ruff lint and format checks separately.
   Removing a comment can change how Ruff wraps a signature.

## Split the inline call argument rule

`complexity/inline-call-argument` has become four independent rules. The
checks and JSON `kind` values are unchanged. Smelt Policy enables all four.
For a project outside Smelt Policy, enable the forms you want.

```yaml
rules:
  complexity/inline-await-argument: on
  complexity/inline-comprehension-argument: on
  complexity/inline-aggregate-argument: on
  complexity/inline-conditional-argument: on
```

1. If your project uses a managed base, run `smelt policy sync`.
2. Preview `smelt config migrate`, then use `smelt config migrate --write`.
   It expands the old entry in each scope and preserves disabled settings
   and reasons. If you have already set a new rule in the same scope,
   reconcile the entries first. Review expanded YAML ignores and remove
   any that no longer hide a finding.
3. Replace the old selector in scripts and inline suppressions with the
   [rule for that argument](structure.md). Smelt leaves comments alone
   because the old name cannot identify which exception you intended.
   Review recorded debt for the old name and rerun `smelt check`.

## Run Ruff separately

Smelt no longer ships or checks Ruff settings. Keep the project's rule
selection and formatting stable during the upgrade.

1. If your development dependencies include `smelt-cli[policy]`, replace it
   with `smelt-cli` and add `ruff` directly. Keep the Ruff version from your
   lockfile for the first run. Update the lockfile and any isolated tool
   installations, including hooks. A project that never used Ruff needs
   only `smelt-cli`.
2. Leave `.smelt/ruff.toml` or `ruff.base.toml` and Ruff's `extend` path in
   place. The file now belongs to the project. Remove its generated header
   when you take over maintenance. Moving the file can change how its test
   globs resolve. Keep any local `extend-select` and `extend-per-file-ignores`.
   Review the result with `ruff check --show-settings path/to/file.py` for
   a source file and a test. Smelt no longer flags replaced Ruff selectors,
   missing workspace roots or stale Ruff settings.
3. If you use Smelt Policy, run `smelt policy sync` after upgrading Smelt.
   Review the diff and commit the updated base. The command leaves Ruff
   files alone, including with `--force`. Refresh the checked-in Smelt skill
   if present. Save local edits before running `smelt skill install --force`.
4. Replace `smelt verify` in hooks, CI and agent instructions with the
   checks below. Run them from the project root and collect each result.
   Skip the first command for projects without a managed Smelt base.

   ```console
   uv run smelt policy check --active
   uv run ruff check --no-fix --no-fix-only
   uv run ruff format --check
   uv run smelt check
   ```

   For [prek hooks](integrations.md#prek-hooks), replace the old
   `smelt-verify` hook with separate local hooks. Use one command per
   `entry`, with `language: system`, `pass_filenames: false` and
   `always_run: true`. Keep the working tree clean by using the read-only
   flags above. See [GitHub Actions](integrations.md#github-actions) for
   annotations.

## Policy and schema paths

New installations keep the managed settings under `.smelt/`. Existing
projects can [move the Smelt base](policy.md#moving-existing-copies) after
upgrading their YAML. The editor schema now lives at
[docs/schema/smelt.schema.json](schema/smelt.schema.json). Old release URLs
keep working. If your editor tracks `main`, run `smelt policy sync` for a
managed project or update the path in the schema line of `smelt.yml`.

## Upgrade from 0.36 to 0.37

Update the CLI, hooks and CI pins together before running `smelt policy sync`.
Smelt 0.36.0 cannot read the new `wiring` exemption in the shared policy.
Keep YAML version 5. Projects using their own policy can skip the sync.

Run `smelt verify` and review any unused exceptions. Remove obsolete
`# noqa: PERF401` comments and redundant Smelt ignores for route parameters,
wiring modules and shared packages. If you installed the project skill,
back up local edits before running `smelt skill install --force`.

## Upgrade directly from 0.34 to 0.37

Projects that used House Policy need the new base **before** migrating their
YAML. Use Smelt 0.37.0 for these steps. Projects without House Policy can
skip to [the YAML migration](#upgrade-to-yaml-version-5).

1. For a package base, replace `pkg:house_policy/base.yml` in `extends` with
   `.smelt/base.yml`. For copies written by `house-policy sync`, replace
   `smelt.base.yml` with `.smelt/base.yml` instead. Keep other local bases.
   Update Ruff's `extend` to `".smelt/ruff.toml"` in the root Ruff settings.
2. If `smelt.base.yml` or `ruff.base.toml` exists at the root, move both
   old copies out of the project for comparison. Otherwise `sync` may still
   select the old paths. Run the following from the project root. If you already moved unmarked copies into `.smelt/`, back up
   local edits before using `smelt policy sync --force` for the first step.

   ```console
   smelt policy sync
   smelt config migrate --review-v5
   smelt config migrate --write
   smelt check
   ```

   Review the preview before writing. Exit code 1 means new blocking findings.
   A regular check still rejects version 4 until the write succeeds.
3. Review the diff, move any local choices into the extending files and
   check that nothing extends the old copies. Update the CLI pin,
   lockfile, CI and hooks together. Remove `--fail-on` and `--show-hints`.

## Upgrade to YAML version 5

An enabled rule is binding. A check returns `0` when clean, `1` for any
reported finding and `2` when Smelt cannot complete the check. Fix the
findings before switching the check in CI.

1. For House Policy, follow the [direct upgrade](#upgrade-directly-from-034-to-037).
   Include local base files, workspace members and the current managed
   policy in the migration. If projects share a local base, preview every
   project before writing the first one.
2. On YAML version 3 or 4, preview the change without updating your project pin.

   ```console
   uvx --from smelt-cli==0.40.0 smelt config migrate --review-v5
   ```

   The preview lists findings that would newly fail the old default check,
   grouped by rule and path. It returns `1` if there are any, `0` if
   there are none and `2` for invalid input. If you already enforced warnings
   in CI, some of these findings were already blocking there.
3. Use Smelt 0.40.0 for the remaining commands. Run `smelt config migrate`
   to inspect the diff. For version 2 first
   resolve the decisions reported by `smelt config migrate --review-v3`.
   Use `smelt config migrate --write` to update all the files together.
   For a shared local base, update each project that extends it in the same
   change. Check the diff for overlapping package overrides.
4. If you use Smelt Policy, run `smelt policy sync` and inspect the policy
   changes separately. Update the CLI pin, lockfile, CI and hooks together.
   Remove `--fail-on` and `--show-hints`. Run `smelt check` from the root.

For example, `complexity/excess-boolean-terms: {severity: hint, max: 5}`
becomes the following setting.

```yaml
version: 5
rules:
  complexity/excess-boolean-terms: {state: on, max: 5}
```

The converter maps `error`, `warning` and `hint` on a named rule to `on`.
It preserves `off`, limits, parameters and reasons. A member must give a
reason to disable an inherited rule. A family or `ALL` can only disable
checks. The converter removes simple level caps that enabled no rules. If
a cap masks `ALL: off` or carries a reason, name the affected rules
individually before retrying.

The converter lists removed selectors and their reasons. Run
`smelt check --select meta/unused-suppression --fix` for retired or unused
inline comments, then `smelt check` to include unused YAML ignore entries.

If a base caps a family or `ALL` and a later file only supplies parameters,
removing the cap can activate a rule. When the preview names such a rule,
set `severity: on` or `severity: off` alongside its parameters in the old
file and rerun the preview. An earlier explicit choice remains in effect.

To try a convention outside the required
check, run `smelt check --select RULE` separately. This check also returns
`1` on findings and respects explicit opt-outs.

For version 3 the converter replaces layer `path` with `feature_path` or
`root_path` and moves optional imports under `optional_imports.extras`,
with `default_entries` for shared entries and `add_entries` for extra ones.
In a tie between equally specific package overrides, the later entry wins.
Use `smelt context TARGET --verbose` to inspect the result.

### Report consumers

Read `schema_version: 4` for check JSON. Replace counts by level with
`summary.findings`, which includes `violations` and `configuration_diagnostics`.
Neither findings nor catalog entries have a severity. Keep `hint` as repair
text. GitHub and SARIF use their fixed `error` level. In context JSON
(`schema_version: 2`), read `rule_details` entries by `state` and replace
`warnings` with `diagnostics`. Debt files keep their version 3 format.
The older upgrade notes below describe their respective releases.

## Upgrade from 0.34 to 0.35

**Breaking change.** The `house-policy` package, all `pkg:` bases and the
workflow `style.yml` are gone. The changelog has the
[migration steps](../CHANGELOG.md#move-from-house-policy-to-smelt-policy), with
the configuration before and after. If you skip 0.35, use the
[direct upgrade](#upgrade-directly-from-034-to-037) instead.

**Breaking change.** `pydantic/discriminator-name-convention` is now
`modeling/discriminator-name-convention`, and it also checks top-level aliases of
dataclasses, TypedDicts and plain classes that share one single-value `Literal`
field. `style.discriminator_name` is unchanged. If your project names the rule,
run `smelt config migrate --write` for `smelt.yml` and `smelt check --fix` for
inline suppressions, and edit `--select` and `--ignore` arguments by hand. Then
review the new findings: each lists the member classes whose field to rename.

**Compatibility for uv workspaces.** A version 4 root's
`architecture.default_third_party` now applies to member layers, including
those in version 3 files. A root that extends Smelt Policy inherits
`deny`. Run `smelt check` at the root and review new imports by layer.
List permitted packages under `third_party.allow` in the layer that needs them.

If a layer deliberately allows everything except a few packages, make that
explicit with `third_party: {default: allow, deny: [requests]}`. A bare
`deny` list conflicts with an inherited deny default. A version 4 member
can also set its own `architecture.default_third_party` for all its layers.
Members can drop a repeated value once they inherit it from the root.
See [layer permissions](architecture.md#layer-placement-and-permissions).

`layout/missing-interface-docstring` is gone. See
[how to remove it](#remove-layoutmissing-interface-docstring).

Review `typing/redundant-optional-collection` exceptions on `__call__` methods.
Before applying unsafe fixes to aliases or model copies, run the project's
tests and type checks and compare any generated schemas before and after.
Run `ruff format` and both linters again. A new `type` statement can wrap a
long line or count toward `complexity/excess-private-definitions` in a module
already at its limit.

## Upgrade from 0.33 to 0.34

No configuration edits are required to keep running. Some rules find more:

- The [House Policy](policy.md) reports three more rules as errors:
  `idioms/forbidden-broad-suppress`, `pydantic/prefer-copy-replace` and
  `typing/redundant-optional-collection`.
- `smelt check --fix --unsafe-fixes --select pydantic/prefer-copy-replace`
  repairs the findings of that rule. It needs Python 3.13 and Pydantic 2.10.
  Review the diff.
- `pydantic/mutable-field-in-frozen-model` follows multiple inheritance and type
  aliases, and checks frozen settings classes. Use `tuple[T, ...]` for a list and
  `Mapping[K, V]` for a dictionary.
- Remove the dead paths in `ignore` entries that `meta/unused-suppression` names.
  It also judges entries in a uv workspace with an omitted member.
- The router rules recognize `Router` from fastapi-canon 0.42 or newer. Projects
  on such a version can get new findings.

Update [hook and CI pins](integrations.md) and refresh a checked-in editor schema with
`smelt config schema > .smelt.schema.json`.

## Upgrade from 0.32 to 0.33

No configuration edits are required to keep running. Some rules find more:

- The [House Policy](policy.md) reports eight more rules as errors;
  the [changelog](../CHANGELOG.md#0330---2026-12-22) names them. Remove your own
  entries for them.
- `smelt check --fix --unsafe-fixes --select typing/prefer-self-return` repairs
  the findings of that rule if the project requires Python 3.11 or later. Review
  the diff.
- If a root entry in `rules` sets only a parameter, such as `{max: 3}`, the rule
  now runs. Add `severity: off` to keep it off.
- Frozen dataclasses and models report `list[str] | None` like `list[str]`. Use
  an immutable type such as `tuple[str, ...]`.
- `pydantic/prefer-secret-type` knows four more key names. Keep a public value
  with an `ignore` entry and its reason.
- Remove `ignore` entries of `layout/file-name-convention` for
  `.pre-commit-config.yaml`, `.pre-commit-hooks.yaml` and `pnpm-lock.yaml`.

`pydantic/prefer-settings` is new and off until you enable it, also in the House
Policy. Update [hook and CI pins](integrations.md) and refresh a checked-in editor
schema with `smelt config schema > .smelt.schema.json`.

## Upgrade from 0.31 to 0.32

No configuration edits are required. The [House Policy](policy.md)
enables the same rules as before. Some rules find more or less:

- Run a full `smelt check` if you list modules under `project.exclude`. An
  import of an excluded module now targets that module, so boundary checks can
  report direct imports they missed before. Import cycles that only ran through
  its parent package are gone.
- Check scripts that repeat `--select` or `--ignore`. The flags now add up;
  before, only the last one counted.
- Run `smelt check --show-hints` and remove the exceptions that
  `meta/unused-suppression` names. `pydantic/prefer-model` skips packages without
  Pydantic, and `complexity/excess-attribute-depth` types inherited attributes.
- Scripts that read `smelt config show` see every active rule, sorted by name.

The new rules are off until you enable them. The
[changelog](../CHANGELOG.md#0320---2026-12-22) lists them. Update
[hook and CI pins](integrations.md) and refresh a checked-in editor schema with
`smelt config schema > .smelt.schema.json`.

## Upgrade from 0.30 to 0.31

- If you extend the [House Policy](policy.md), its new base
  requires [YAML version 4](#upgrade-to-yaml-version-4). Convert layer paths
  and optional imports by hand. Check your local `default_third_party` and
  layer permissions before relying on the base's deny default. The base now
  reports all its enabled rules as errors.
- Other projects can keep YAML version 3. Check [test helpers](testing.md#test-discovery)
  for newly reported comments, docstrings, tool suppressions and imports.
- Replace brackets and braces in document globs with separate patterns.
  Run a full `smelt check` to find local budgets that match no files.
  Use `smelt context README.md` to inspect the effective budget for a page.
- Refresh a checked-in editor schema with
  `smelt config schema > .smelt.schema.json` and update [hook and CI pins](integrations.md).

## Upgrade to YAML version 4

Version 3 remains supported. `smelt config migrate --write` upgrades older
files to version 3 and leaves versions 3 and 4 alone. To adopt version 4,
upgrade Smelt in development and CI and refresh your editor schema. Review
each composition of bases and project policy together. The effective version
selects the syntax **after** mappings merge and lists replace. A workspace
member inherits the root version unless it declares its own.

For example, this version 3 project checks `app` and `app.models` without
the models extra.

```yaml
version: 3
project: {root_packages: [app]}
architecture:
  layers:
    domain: {path: domain, third_party: deny}
    api: {path: api, may_depend_on: [domain], third_party: {default: deny, allow: [fastapi]}}
  optional_import_entries: [app]
  optional_imports:
    models: {entries: [app.models], imports: [pydantic_ai]}
```

The equivalent version 4 file keeps both entry points and the same permissions.

```yaml
version: 4
project: {root_packages: [app]}
architecture:
  default_third_party: deny
  layers:
    domain:
      root_path: domain
      may_depend_on: []
    api:
      root_path: api
      may_depend_on: [domain]
      third_party: {allow: [fastapi]}
  optional_imports:
    default_entries: [app]
    extras:
      models: {add_entries: [app.models], imports: [pydantic_ai]}
```

- Use `feature_path` in a feature layout and `root_path` otherwise. Keep
  existing `modules` alongside either path. For automatic assignment under
  one package, see [layer placement](architecture.md#layer-placement-and-permissions).
- Use `add_entries` to preserve the old union. An explicit `entries` list in
  v4 replaces the defaults for that extra. Setting both is an error.
- Keep each local `third_party.default` unless its value matches the shared
  default. Check that layers with no local policy still have the intended access.
- Named package and override maps, exclusion lists and cross-feature lists
  remain valid. Only list entries take several `match` targets; a named entry
  keeps one. If multiple overrides set an option on the same package,
  more literal segments win, then the later declaration. Review ties when
  moving to v4.

Compare `smelt context MODULE --verbose` for representative modules and run `smelt check`
before and after the edit. Review changes in the reported import paths and
optional entry points as well as the finding count.

## Upgrade to YAML version 3

Since 0.25.0, Smelt no longer reads version 2 of `smelt.yml`. Convert it in
the same change that raises the version. You can come directly from any release
that uses version 2; the migration also knows the rule names they had.

1. Install 0.40.0 locally, for example with `uv tool install smelt-cli==0.40.0`.
   The converter now continues through [version 5](#upgrade-to-yaml-version-5)
   in the same run.
2. Run `smelt config migrate --review-v3` on the v2 project. If it stops at
   `call_argument_kinds`, replace that [setting](#inline-call-arguments) first.
   Reconcile incompatible severities and partial selections in each affected scope.
   An exception for a merged rule would cover more findings than before.
   Write the new rule name to accept that scope, for example
   `# smelt: ignore[visibility/prefer-private-symbol] -- External plugin API`,
   or remove the exception. Move blanket or file exceptions to reasoned YAML
   entries. If a debt file still records findings, keep a copy for review, then
   remove the file and its `debt` setting. The next step converts empty ones.
3. Run `smelt config migrate` to preview the changes to your local files. Use
   `smelt config migrate --write` to apply a validated conversion. It also
   updates the release in the editor schema URL. Refresh a local copy with
   `smelt config schema > .smelt.schema.json`. Anchors and `<<` merge keys
   survive; the summary names each entry the command had to write out.
4. Run `smelt check --select meta/unused-suppression --fix` to rename the
   remaining inline exceptions. The [catalog mapping](proposals/rule-catalog.md)
   lists every former name. Then run `smelt config show --sources` and a full
   `smelt check`.
5. Update your [hook and CI pins](integrations.md) to 0.40.0 and refresh the
   bundled agent reference with `smelt skill install --force`. Scripts that
   read JSON reports need the [new field names](#use-full-rule-names).

The [billing example](proposals/billing-v3.yml) shows the intermediate v3 layout.
Move package policies from `style.overrides` to `overrides` and put their
conventions under `style`. Set thresholds on the [rule itself](configuration.md#rule-parameters).
Declared policies activate their checks in scope. Use `rules` to select
or disable individual checks.

## Rename the framework rules

Smelt 0.27.0 names the family of a library rule after its library.
The `frameworks` family no longer exists, and a configuration with the old names
is rejected with the new name in the message.

| Before | Now |
| --- | --- |
| `frameworks/fastapi-canon-contract-in-router` | `fastapi-canon/contract-in-router` |
| `frameworks/forbidden-settings-default` | [removed](#remove-pydanticforbidden-settings-default) |
| `frameworks/prefer-pydantic-model` | `pydantic/prefer-model` |
| `frameworks/prefer-secret-type` | `pydantic/prefer-secret-type` |
| `frameworks/redundant-dishka-provider` | `dishka/redundant-provider` |

1. Upgrade Smelt.
2. Run `smelt config migrate` to preview and `smelt config migrate --write` to
   apply. It renames the entries under `rules`, `overrides` and `ignore` in the
   root file, its local bases and the workspace members. Comments, quotes and
   anchors stay as written.
3. Run `smelt check --select meta/unused-suppression --fix` to rename inline
   exceptions.
4. Replace a `frameworks` family entry or `--select frameworks` by hand with
   `dishka`, `fastapi`, `fastapi-canon` or `pydantic`.

Debt files need no change: recorded findings keep matching, and the next
`smelt debt` writes the new names. Reports show the new name as `code` and
`rule`, the new family as `category`, and rule pages moved to
`docs/rules/<library>/`.

## Remove project-defined rules

Smelt 0.26.0 no longer loads project-defined rules. It runs only
its built-in rules and executes no project code. A `smelt.yml` that still
declares `plugins` is a configuration error, even with an empty list.

1. Delete `plugins` from your `smelt.yml` and its local bases, and delete the
   rule modules it lists. Coming from version 2, do this before
   `smelt config migrate`, which otherwise stops at the key.
2. Remove the names of those rules, such as `acme/domain-clock`, from `rules`,
   `ignore`, `--select` and inline suppressions. Also remove a `project` family
   entry from `rules`. Smelt reports names that are left over as unknown.
3. Delete the entries of those rules from the debt file. `smelt debt` keeps
   entries of rules it does not run.
4. To keep banning a call or attribute, declare it in Ruff's
   [`banned-api`](https://docs.astral.sh/ruff/settings/#lint_flake8-tidy-imports_banned-api)
   and enable `TID251`. Exempt paths with `per-file-ignores`; Ruff does not know
   Smelt's layers. To restrict who imports a package, use
   [`architecture.third_party`](architecture.md#third-party-libraries).

Python code can no longer import `Rule`, `calls` or `references` from
`smelt.rules`. Policies without `plugins` keep their findings and policy hash.

## Remove docs/excess-paragraph-words

The release after 0.41 removes `docs/excess-paragraph-words` without a
replacement. Splitting a paragraph in two satisfied the rule and left the text as
long. Limit the prose of a file with `docs.prose_budgets`.

1. In a project with Smelt Policy, run `smelt policy sync`. The old copy of
   the base names the rule.
2. Use `smelt config migrate --write` to remove the rule from `rules`,
   `overrides` and `ignore`. Preview it without `--write`: a comment right after
   a removed entry is deleted as well.

Paragraphs you already split can stay as they are.

## Move mirror exclusions to ignore entries

The release after 0.41 removes `tests.mirror_exclude`. An `ignore` entry does the
same, needs a reason and is reported once a path matches nothing.
`smelt config migrate --write` rewrites the key and uses its comments as the reason:

```yaml
# Before
tests:
  layout: mirror
  mirror_exclude:
    # A browser run spans the whole application.
    - tests/e2e/**

# After
tests:
  layout: mirror
ignore:
  - rule: tests/misplaced-test
    paths:
      - tests/e2e/**
    reason: A browser run spans the whole application.
```

Then shorten the list. A test of a whole package needs no exception with
`tests.mirror_suffixes: true`: rename `tests/billing/test_refunds.py` to
`tests/billing/test_billing_refunds.py`.

## Remove idioms/prefer-callable-instance

Smelt 0.38 removes `idioms/prefer-callable-instance` without a
replacement. A configuration that names it is rejected, even where the rule
is `off`. Update Smelt first, then clean up.

1. If you use Smelt Policy, run `smelt policy sync` to replace the shared copy.
2. Use `smelt config migrate --write` to remove the rule from `rules`,
   `overrides` and `ignore`.
3. Run `smelt check --select meta/unused-suppression --fix` to delete it from
   inline exceptions, and delete its entries from the debt file.

Classes you already changed to `__call__` can stay as they are.

## Remove pydantic/forbidden-settings-default

Smelt 0.38 removes `pydantic/forbidden-settings-default` without
a replacement. Defaults in settings classes are fine.

1. In a project with Smelt Policy, run `smelt policy sync`. The old copy of
   the base names the rule.
2. Use `smelt config migrate --write` to remove the rule from `rules`,
   `overrides` and `ignore`, even where it was off. Preview it without `--write`:
   a comment right after a removed entry is deleted as well.
3. Run `smelt check --select meta/unused-suppression --fix` to delete it from
   inline exceptions, and delete its entries from the debt file.

## Remove layout/missing-interface-docstring

Smelt 0.35 removes `layout/missing-interface-docstring` without a
replacement. For House Policy copies, follow the
[direct upgrade](#upgrade-directly-from-034-to-037) first. Use
`smelt config migrate --write` to remove it from `rules` and `ignore`, even
when the rule was off. Run
`smelt check --select meta/unused-suppression --fix` to delete the rule from
inline exceptions, and delete its entries from the debt file.

Docstrings on interfaces stay allowed under `docstrings: interfaces`. Keep those
that say what the signature cannot, such as errors, the meaning of `None`,
ordering or units, and delete the rest. A method whose body was only the
docstring then needs `...`.

## Remove tests/missing-mirror-test

Smelt 0.26.0 removes `tests/missing-mirror-test` without a
replacement. Use `smelt config migrate --write` to remove it from `rules`
and `ignore`. Run
`smelt check --select meta/unused-suppression --fix` to delete it from inline
exceptions, and delete its entries from the debt file. Keep
`tests.layout: mirror` to check where existing tests live.

## Remove idioms/missing-broad-except-reason

Smelt 0.26.0 removes `idioms/missing-broad-except-reason`. Use
`smelt config migrate --write` to remove it from `rules` and `ignore`. Run
`smelt check --select meta/unused-suppression --fix` to delete it from inline
exceptions, and delete its entries from the debt file.

Enable Ruff's [`BLE001`](https://docs.astral.sh/ruff/rules/blind-except/)
instead. It accepts a handler that raises again or logs the traceback, not one
that only has a comment. Catch the exceptions the code can handle, or log with
`logger.exception`.

## Use full rule names

The catalog now has 114 built-in rules. Use the same qualified name in YAML,
`--select`, `--ignore`, `explain` and source comments. For example, replace
`VIS009` with `visibility/prefer-private-symbol` after reviewing the expanded
scope. A family can cap active checks in YAML. Inline exceptions require one
full name and a reason. The [mapping](proposals/rule-catalog.md) lists all 122
previous names and the five groups that now share a severity.

JSON reports use schema version 3. Read `rule` on findings and `name` on
catalog entries. The old `code` field is gone. Debt format 3 identifies rules by
name. Old baselines cannot be relabeled safely because a merged rule may report
new findings. Keep a copy of the old baseline, compare findings without debt,
and review each outstanding exception before recording a new baseline with
`smelt debt`.

## Inline call arguments

Remove `call_argument_kinds` from `style` and from package overrides.
For current versions, [select the individual rules](#split-the-inline-call-argument-rule)
in the same scope. Each of the old `await`, `comprehension` and `aggregate`
filters has a matching rule. Review the conditional rule separately.

## 0.23.0 to 0.24.0

1. Update your [hook and CI pins](integrations.md) to 0.24.0 and refresh the
   bundled agent reference with `smelt skill install --force`. If you pin the
   editor schema, update its [URL](configuration.md#a-small-python-project)
   to `v0.24.0` for completion of the new rule names.
2. If you extend this repository's [house policy](policy.md),
   update its Git tag to `v0.24.0` together with the CLI. Smelt 0.23.0 rejects
   the new rule names. Run `uv lock` and `uv run smelt check --fail-on warning`
   to review the full project. The policy enables IDM010 as an error and
   TYP011 and IDM011 as warnings. It also raises TYP009 from hint to warning.
   FWK006 stays off unless you enable it.
3. If you already enable [TYP009](rules/modeling/anonymous-dict-return.md), including through
   `style.anonymous_dict_min_keys`, check for new findings at local dictionary
   assignments. Smelt can trace `return user` back to the dictionary even
   if a call such as `save_user(user)` intervenes. It now skips `to_json`,
   so previous findings in that serializer disappear.
4. Preview the four new rules without editing your configuration.

   ```bash
   smelt check --select TYP011,IDM010,IDM011,FWK006 --show-hints
   ```

   See [records and keyword arguments](structure.md#records-and-keyword-arguments)
   for a configuration that limits FWK006 to input packages. Keep `TypedDict`
   where callers require a mapping. When rewriting `**` expressions, preserve
   evaluation order, key precedence and the difference between an omitted
   field and a field set to `None`.

## 0.22.1 to 0.23.0

1. Update your [hook and CI pins](integrations.md) to 0.23.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. `extends` accepts a list of [local bases](configuration.md#shared-local-policy).
   An existing `extends: ../smelt.base.yml` needs no change.
   `smelt config show --sources` lists the files a project loads.
3. A declared policy now enables the rule that checks it. If 0.22 reported the
   configuration warning `... is not enabled; add "<rule>: <severity>" under
   rules`, that rule now runs at its catalog severity instead:

   ```yaml
   tests:
     layout: mirror      # 0.22: warning about tests/misplaced-test
                         # 0.23: tests/misplaced-test reports errors
   ```

   Run `smelt check` once after upgrading. For each rule that starts to report,
   fix the findings, record them with `smelt debt`, or keep the policy
   unchecked as before:

   ```yaml
   rules:
     tests/misplaced-test: off
   ```

   A configuration without that warning behaves as before. Entries that only
   repeat a declared policy at the catalog severity, such as
   `architecture/layer-boundary: error` beside `architecture.layers`, are no
   longer needed; keep them when you want the list in one place.
   `smelt rules --all` shows which rules the configuration enables.
4. Optionally replace a committed `.smelt.schema.json` with the published
   schema. Change the modeline and delete the file:

   ```yaml
   # yaml-language-server: $schema=https://raw.githubusercontent.com/mathisarends/smelt/v0.23.0/smelt.schema.json
   ```

   Keep the local file if your editor works offline; `smelt init --schema-file`
   still writes it.

## 0.22.0 to 0.22.1

1. Update your [hook and CI pins](integrations.md) to 0.22.1 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. You can run Smelt on Python 3.15. CI exercises the full suite and checks
   distribution installs on Linux, Windows and macOS.

## 0.21.0 to 0.22.0

1. Update your [hook and CI pins](integrations.md) to 0.22.0 and refresh the
   bundled agent reference with `smelt skill install --force`. Existing policies,
   debt files and report integrations can be used as-is.
2. Preview the new test-quality hints with `smelt check --select TST017` and
   `smelt check --select TST018`. [TST017](rules/tests/parameter-dependent-branch.md) reviews outcome checks
   guarded by a branch on a parameter. [TST018](rules/tests/inline-cleanup.md) reviews test
   bodies that clean up in a `finally` block. To keep both enabled, add them to
   your existing `rules` map:

   ```yaml
   rules:
     tests/parameter-dependent-branch: hint
     tests/inline-cleanup: hint
   ```

3. Optionally enable [TYP010](rules/typing/literal-duplicates-enum.md) to review `Literal` types that
   repeat a `StrEnum`'s values, or [FWK005](https://github.com/mathisarends/smelt/blob/v0.37.0/docs/rules/pydantic/forbidden-settings-default.md) to warn about
   Pydantic settings defaults. With FWK005, provide values in each environment
   before removing defaults from settings classes.

## 0.20.0 to 0.21.0

1. Update your [hook and CI pins](integrations.md) to 0.21.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. If your policy names [MOD002](rules/modeling/forbidden-class-affix.md), preview the YAML changes with
   `smelt config migrate` and apply them with `smelt config migrate --write`.
   Replace `modeling/forbidden-base-class-affix` with
   `modeling/forbidden-class-affix` in inline suppressions, CLI selectors and
   scripts that match rule names. Preview inline repairs with
   `smelt check --select MET001 --diff`. Existing `MOD002` codes and debt
   entries still work. The default checks `Base`. Set
   `style.forbidden_class_affixes` to supply a replacement list, including
   `Base` if it should still be checked.
3. If you enable [TST007](rules/tests/vacuous-assertion.md), review new findings for tests whose
   outcome checks can all be skipped by a result-dependent `if` or `match`.
   Assert the expected condition directly or check the outcome on every branch.
4. Enable the [new rules](../CHANGELOG.md#0210---2026-11-28) individually if
   they fit your policy. Project plugins can also use
   [reference matchers and module exclusions](https://github.com/mathisarends/smelt/blob/v0.25.0/docs/project-rules.md#match-references-and-exclude-modules).

## 0.19.0 to 0.20.0

1. Update your [hook and CI pins](integrations.md) to 0.20.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. Selecting a single rule now produces a [grouped text report](cli.md#adopting-one-rule).
   If a script parses the previous finding-by-finding output, add `--verbose`
   or use `--format concise` or `--format json`.
3. If you use [LAY004](rules/layout/definition-order.md), review new ordering findings around
   methods decorated with `abstractmethod`, `cached_property`, `final` or
   `override`.

## 0.18.0 to 0.19.0

1. Update your [hook and CI pins](integrations.md) to 0.19.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. If you use [IDM002](rules/idioms/prefer-match-type-dispatch.md), review new findings for adjacent
   `isinstance` guards that end in `return` or `raise`. The JSON field
   `expected.form` distinguishes `guard` from `elif` findings.
3. To add [project rules](https://github.com/mathisarends/smelt/blob/v0.25.0/docs/project-rules.md), list trusted local Python modules
   under `plugins` and enable their rules by name. Smelt runs these modules
   when it loads the policy, including in commit hooks and CI.

## 0.17.0 to 0.18.0

1. Update your [hook and CI pins](integrations.md) to 0.18.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. If you already run [TST011](rules/tests/nondeterministic-data.md), review new findings for
   wall-clock reads in tests. Projects running IDM006 may
   need to explain broad exception handlers where a linter directive was the
   only preceding comment.
3. Existing policies, debt files and report integrations can be used as-is.
   Set `SMELT_NATIVE_CHECK=0` to run a check through the Python CLI when
   comparing its output with the new native path.

## 0.16.1 to 0.17.0

1. Update your [hook and CI pins](integrations.md) to 0.17.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. Smelt no longer writes `.smelt_cache/`. Delete an existing directory and its
   ignore entry when convenient. `--no-cache` and `SMELT_DAEMON` are still
   accepted and have no effect, so scripts that pass them keep working.
3. A hook or install that builds from a Git checkout or source distribution
   needs Rust 1.98+ and a platform linker. Release wheels need neither.
4. Policies, debt files and report integrations can be used as-is.

## 0.16 to 0.16.1

1. Update your [hook and CI pins](integrations.md) to 0.16.1 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. The first check with the new version populates its cache. Full, staged and
   changed checks can then share unchanged source facts. Existing policy and
   report integrations can be used as-is.

## 0.15 to 0.16

1. Update your [hook and CI pins](integrations.md) to 0.16.0 and refresh the
   bundled agent reference with `smelt skill install --force`.
2. Review the additional edits before running `smelt check --fix`. Use
   `smelt check --diff` to preview safe edits and add `--unsafe-fixes` to
   include edits that can change behavior. For example, splitting instance
   assignments ([IDM001](rules/idioms/bundled-instance-assignment.md)) can write an attribute before a
   later value raises an exception.
3. Use `smelt check --diff --suggestions` to preview fixes with the existing
   `display` applicability. Text and concise reports now label these fixes
   `[suggestion]` and count them in the summary.

## 0.14 to 0.15

1. Update your [hook and CI pins](integrations.md) to 0.15.0 and refresh the
   bundled agent reference with `smelt skill install --force`. Existing
   `version: 2` configurations remain valid.
2. Run `smelt check --fail-on warning`. If an ARC007 or IMP001 suppression on
   a facade import becomes unused after the upgrade, review the import and
   remove the obsolete suppression.
3. To get [IMP004](rules/api/prefer-facade-import.md) suggestions for third-party imports, list
   the packages in `style.third_party_reexports` and enable
   `imports/prefer-package-import`. Run Smelt in the environment that has
   those dependencies installed, including when invoking it from a hook.
4. If a script reads the JSON report from `smelt check --fix`, replace accesses
   to `fixes.ordering` and `fixes.none_defaults` with the shared `fixes.applied`
   count, `fixes.files` list and `fixes.skipped` entries. Each skipped entry
   has `path`, `code`, `line` and `reason`. Use the finding's `fix_reason`
   for LAY004 sections that Smelt cannot safely rewrite.

## 0.13 to 0.14

Upgrade the config and existing suppressions together:

1. Run `smelt config migrate` with Smelt 0.14. If a rule lacks its required
   policy, configure it where the rule should run or remove the entry if it was
   intentionally inactive. Review the diff and apply it with
   `smelt config migrate --write`. The command upgrades to `version: 2` and
   converts the workspace root, its `extends` bases and every member together.
2. Replace old `SMT?` identifiers in inline `# smelt: ignore[?]` comments by
   hand. For example, replace `SMT420` with `tests/private-access` or `TST002`,
   and keep the comment's reason. Use the [code table below](#use-the-family-rule-codes).
3. Update the [hook and CI pins](integrations.md) and run the full check with
   `smelt check --fail-on warning`.

### Use the family rule codes

Rule codes now start with their family, so a code tells you what kind of
finding it is: `ARC` architecture, `IMP` imports, `LAY` layout, `VIS`
visibility, `MOD` modeling, `TYP` typing, `CPX` complexity, `IDM` idioms, `FWK`
frameworks, `TST` tests and `MET` meta. Findings, JSON, SARIF and the rule pages
use the new codes, so update scripts or dashboards that match on `SMTnnn`.

Old codes are no longer accepted. Smelt rejects them in `rules`, `ignore`,
`--select`, `--ignore` and `smelt explain`, and each error names the new code.
`smelt config migrate` replaces old codes in `rules` with rule names and in
`ignore` with the new codes; rewrite old prefixes such as `SMT3` by hand, for
example with a family name. Inline suppressions with old codes no longer
suppress anything; `meta/unused-suppression`, on by default, reports each one
with its new code. Prefer rule names in suppressions; they do not change. Existing debt baselines keep matching without regeneration.

<details>
<summary>Old and new codes</summary>

| New | Old |
| --- | --- |
| ARC001 | SMT101 |
| ARC002 | SMT102 |
| ARC003 | SMT103 |
| ARC004 | SMT104 |
| ARC005 | SMT105 |
| ARC006 | SMT106 |
| ARC007 | SMT107 |
| ARC008 | SMT109 |
| ARC009 | SMT111 |
| ARC010 | SMT112 |
| ARC011 | SMT301 |
| ARC012 | SMT305 |
| ARC013 | SMT306 |
| ARC014 | SMT307 |
| CPX001 | SMT322 |
| CPX002 | SMT340 |
| CPX003 | SMT345 |
| CPX004 | SMT352 |
| CPX005 | SMT359 |
| CPX006 | SMT363 |
| CPX007 | SMT364 |
| FWK001 | SMT327 |
| FWK002 | SMT328 |
| IDM001 | SMT314 |
| IDM002 | SMT315 |
| IDM003 | SMT333 |
| IDM004 | SMT344 |
| IDM005 | SMT348 |
| IDM006 | SMT350 |
| IDM007 | SMT356 |
| IDM008 | SMT362 |
| IMP001 | SMT108 |
| IMP002 | SMT110 |
| IMP003 | SMT308 |
| IMP004 | SMT319 |
| LAY001 | SMT302 |
| LAY002 | SMT309 |
| LAY003 | SMT312 |
| LAY004 | SMT313 |
| LAY005 | SMT317 |
| LAY006 | SMT329 |
| LAY007 | SMT331 |
| LAY008 | SMT334 |
| LAY009 | SMT336 |
| LAY010 | SMT368 |
| LAY011 | SMT370 |
| MET001 | SMT901 |
| MET002 | SMT902 |
| MET003 | SMT903 |
| MET004 | SMT904 |
| MOD001 | SMT318 |
| MOD002 | SMT323 |
| MOD003 | SMT324 |
| MOD004 | SMT341 |
| MOD005 | SMT349 |
| MOD006 | SMT351 |
| MOD007 | SMT353 |
| MOD008 | SMT354 |
| MOD009 | SMT355 |
| MOD010 | SMT357 |
| MOD011 | SMT360 |
| MOD012 | SMT361 |
| TST001 | SMT401 |
| TST002 | SMT420 |
| TST003 | SMT421 |
| TST004 | SMT422 |
| TST005 | SMT423 |
| TST006 | SMT424 |
| TST007 | SMT425 |
| TST008 | SMT426 |
| TST009 | SMT427 |
| TST010 | SMT428 |
| TST011 | SMT431 |
| TYP001 | SMT310 |
| TYP002 | SMT311 |
| TYP003 | SMT321 |
| TYP004 | SMT337 |
| TYP005 | SMT338 |
| TYP006 | SMT346 |
| TYP007 | SMT347 |
| TYP008 | SMT371 |
| VIS001 | SMT316 |
| VIS002 | SMT320 |
| VIS003 | SMT330 |
| VIS004 | SMT335 |
| VIS005 | SMT339 |
| VIS006 | SMT343 |
| VIS007 | SMT367 |
| VIS008 | SMT369 |
| VIS009 | SMT429 |
| VIS010 | SMT430 |

</details>

### Enable the rules your policies used to enable

Version 0.23.0 [enables the rule of a declared policy](#0221-to-0230) again;
this step applies to 0.14 through 0.22. A declared policy no longer enables its
rule. Name every rule you want checked under `rules`:

```yaml
# before: layers and the mirror layout enabled their rules implicitly
architecture:
  layers:
    domain: {modules: [app.domain]}
tests:
  layout: mirror

# after
architecture:
  layers:
    domain: {modules: [app.domain]}
tests:
  layout: mirror
rules:
  architecture/layer-boundary: error
  tests/misplaced-test: error
```

The migration adds an entry at the catalog severity for each declared policy.
An option set only in a style override, such as `dataclass_options`,
is enabled in that override's `rules`, so its built-in default does not start
checking other packages. Until you migrate, each unnamed policy is a
configuration warning that fails `--fail-on warning`. Set the rule to `off` to
keep a policy unchecked. Enabling a rule whose required policy is missing is now
a configuration error instead of a silent no-op.

### Move limits into their rule entries

Rules that count something take their limit as `max` in their `rules` entry.
The `style` and `tests` limit options were removed:

| Removed option | Rule entry |
| --- | --- |
| `style.max_module_imports` | `imports/excess-module-imports: {severity: hint, max: N}` |
| `style.max_positional_parameters` | `complexity/excess-positional-parameters: {severity: warning, max: N}` |
| `style.max_comprehension_loops` | `complexity/excess-comprehension-loops: {severity: hint, max: N}` |
| `style.max_constructor_decisions` | `complexity/excess-constructor-decisions: {severity: hint, max: N}` |
| `style.max_private_definitions` | `visibility/excess-private-definitions: {severity: hint, max: N}` |
| `tests.max_patches_per_test` | `tests/excess-patches: {severity: error, max: N}` |

```yaml
# before
version: 1
style:
  max_positional_parameters: 3
  overrides:
    api:
      match: app.api
      max_positional_parameters: 2

# after
version: 2
rules:
  complexity/excess-positional-parameters: {severity: warning, max: 3}
style:
  overrides:
    api:
      match: app.api
      rules:
        complexity/excess-positional-parameters: {max: 2}
```

The migration keeps an existing severity and moves an option's reason into
the entry. An override or member entry that sets only `max` inherits the
enclosing severity. The patch limit stays project-wide: it is only valid in
the root `rules`.

### Replace project.coverage with the guard rule

`project.coverage` was removed. Enable the guard in the root config instead:

```yaml
# before
project:
  coverage: strict

# after
rules:
  architecture/uncovered-source: error
```

`--strict-coverage` still enables it for one run. The guard always reports
errors and cannot be enabled in a workspace member.

### Move layer assignments into layers

Smelt 0.14 removes `architecture.modules`. Run `smelt config migrate` to
preview the assignments grouped by layer, then apply the migration with
`--write`.

```yaml
# before
architecture:
  modules: {app.api: adapters, app.core: domain}

# after
architecture:
  layers:
    adapters:
      modules: [app.api]
    domain:
      modules: [app.core]
```

The migration retains existing layer settings, including `path` for packages
inside features. It preserves assignments from the selected `extends` chain
and migrates workspace member architectures in their own files. Resolve
conflicting layer assignments before writing the migration. If several projects
share a base, review each project's effective layer lists after migrating it.

## 0.12 to 0.13

Preview the mechanical changes with `smelt config migrate`. Review the diff,
then use `smelt config migrate --write` to apply it. Use `--config PATH` to
choose the declaring YAML file. Comments and rule severities carry forward.
Conflicts require manual review before writing. Review workspace ownership and
migrate inherited files separately.

0.13.0 changes configuration keys, rule names and uv workspace policy ownership.
YAML version 1, check report schema 2 and CLI exit codes carry forward. Existing
debt keeps its identity for rules that retain their SMT code.

### Upgrade checklist

1. **Migrate configuration.** Use the [key mapping](#split-style-from-package-architecture)
   in the root, every local `extends` base and each member file. Move
   project-wide conventions to `style`. Keep package-specific conventions
   and source rule settings under `style.overrides`. Move required/public modules
   and facade thresholds to `architecture.packages`.
2. **Review workspace ownership.** Keep `project.workspace: uv`, shared
   style and rules, graph options, canonical exports and `architecture.members`
   in the root. Move each member's feature, layer, package API and style
   override entries to that member's file. A member's `match` must start with
   one of its own top-level package names. Split a pattern such as `*.domain`
   into one entry per matching package, for example `api.domain` in the member
   that owns `api`. Copy any root layout that previously covered member
   packages into the members that still need it. A root project may continue to
   declare a layout for its own packages. Review cross-member allowances
   independently of local layers.
3. **Update rule selectors.** Use canonical `family/finding` names or stable
   SMT codes in root/member rules, style overrides, CI and hooks. Replace broad
   enabling selectors with individual entries. Use the
   [renames](#renamed-rules) and [merged codes](#merged-rules) below.
4. **Review activation and exceptions.** Source conventions tied to a rule now
   enable it where the option applies. Review the new findings from values such
   as `private_attribute_boundary`, `call_argument_kinds`, `str_enum_values`
   and the `max_*` limits. Explicit SMT345 and SMT110 use limits of 5 and 20
   where the project sets none. Give each member exception its justification
   with `{severity: ..., reason: ...}` or `{value: ..., reason: ...}`. Move any
   legacy `reasons` entries beside their corresponding values. Equally specific
   style overrides for the same package must agree on values they both set.
5. **Migrate suppressions and debt.** Update inline comments to the surviving
   SMT codes. For merged-code debt, run `smelt debt --prune`, review the
   findings under the surviving rules, then record the debt you intend to
   keep. Member debt files may take precedence over workspace root debt.
6. **Update report consumers.** JSON check findings and `smelt rules --format json`
   use canonical families and rule names. Merged checks may provide an
   `expected.kind`. `smelt config show --sources` exposes member settings under
   `workspace_members` alongside `config`. `smelt context TARGET --format json`
   includes `style` and `rule_details` for resolved values and reasons.
   Scripts parsing `--format concise` should account for the rule name between
   the SMT code and the message. Explicit `--statistics` includes hints even
   without `--show-hints`.
7. **Refresh tools and verify.** Update dependency, hook and CI pins together
   after migrating the policy.

   ```bash
   uv tool install --upgrade 'smelt-cli==0.13.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.13.0]` for isolated Python hooks,
   `rev: v0.13.0` for source hooks and `uvx --from smelt-cli==0.13.0 smelt check`
   in CI. Run `prek install` after updating hooks. Regenerate the editor schema
   with `smelt config schema > .smelt.schema.json` and refresh the installed skill
   with `smelt skill install --force`. Inspect a source or planned path with
   `smelt context`. Run a full `smelt check --fail-on warning` and review changes
   in behavior before using changed or staged comparisons.

A config error for a retired selector names its replacement, for example
`private-symbol-import` becomes `visibility/foreign-private-access` and
`SMT366` becomes SMT340 `complexity/inline-call-argument`.

### Split style from package architecture

Move project-wide conventions from `structure` to `style`. Split each old
`structure.contracts` entry according to which fields it sets. Keep the same
`match` in both new entries when one old contract supplied both kinds of policy.

```yaml
# 0.13 replacement for one mixed contract named "orders"
style:
  max_positional_parameters: 3
  overrides:
    orders:
      match: app.orders
      max_positional_parameters: 5
      rules: {visibility/internal-public-member: warning}
architecture:
  import_graph: {type_checking: include, transitive: true}
  packages:
    orders:
      match: app.orders
      public: ['.']
      required: [domain]
      min_imports_to_bundle: 3
      min_importers_to_export: 2
```

| Before | Use in 0.13 |
| --- | --- |
| `structure` project conventions | `style` |
| `structure.contracts.<name>` style options, rule settings and reasons | `style.overrides.<name>` |
| `structure.contracts.<name>` public, required and facade policy | `architecture.packages.<name>` |
| `structure.canonical_exports` | `architecture.canonical_exports` |
| `architecture.imports` | `architecture.import_graph` |
| `structure.imports` | `style.imports` |
| `bundle_imports_at` | `min_imports_to_bundle` |
| `export_at` | `min_importers_to_export` |
| `module_import_exempt` | `module_import_exemptions` |
| `tests.unmirrored` | `tests.mirror_exclude` |
| `tests.forbid_mocks_in` | `tests.forbidden_mock_paths` |

Threshold values migrate verbatim. A `max_*` option permits up to that number
and a `min_*` threshold starts reporting at that number. The facade bundle
threshold counts distinct import paths inside a package. The export threshold
counts external importing modules that use a symbol. `exclude` names paths
outside the selected check, and exemptions describe an exception within a rule.
Architecture uses `allow` and `deny` for access. Style uses `forbid` for syntax
conventions.

### Explicit rule activation

Replace the former `information-hiding` selector with its five rules at the
former severity:

```yaml
rules:
  visibility/internal-public-member: warning          # SMT316
  visibility/internal-public-module-symbol: warning   # SMT320
  visibility/internal-public-attribute: warning       # SMT335
  visibility/test-only-public-function: warning       # SMT429
  visibility/test-only-public-attribute: warning      # SMT430
```

These five codes also form the equivalent comma-separated CLI selection. The `visibility` family covers
additional rules. Use named entries from `smelt init --maintainability` or a
local `extends` file to replace the unreleased `smelt:recommended` preset.
Families and `ALL` in YAML can disable or cap active rules. Named `on` uses
the catalog severity.

### Renamed rules

The following reviews use more precise names. Their SMT codes still identify the
same checks and debt entries.

| Code | Previous name | Canonical name |
| --- | --- | --- |
| SMT108 | `package-import-fanout` | `imports/excess-package-imports` |
| SMT322 | `deep-object-navigation` | `complexity/excess-attribute-depth` |
| SMT349 | `stateful-dataclass` | `modeling/dataclass-field-mutation` |
| SMT359 | `nested-conditional-expression` | `complexity/forbidden-nested-conditional` |
| SMT363 | `complex-comprehension` | `complexity/excess-comprehension-loops` |
| SMT364 | `constructor-logic` | `complexity/excess-constructor-decisions` |

0.13 renames every rule to `family/finding` and merges seven pairs of rules. YAML
version 1, report schema 2, exit codes, the default rule set and every unmerged
SMT code stay the same. See the
[full rule-name mapping](../CHANGELOG.md#renamed-rules) in the changelog.

### Merged rules

| Retired | Use instead | Notes |
| --- | --- | --- |
| SMT325 | SMT309 `layout/module-docstring-convention` | `module_docstrings: require` and `forbid` both enable it. |
| SMT326 | SMT323 `modeling/forbidden-base-class-affix` | It reports both prefix and suffix. |
| SMT332 | SMT331 `layout/file-name-convention` | There is one finding per file. |
| SMT342 | SMT341 `modeling/str-enum-value-convention` | Set `style.str_enum_values: auto` if you used SMT341 for auto values. The default `explicit` matches the former SMT342. |
| SMT358 | SMT357 `modeling/implicit-duration-unit` | It also reports unitless duration names. |
| SMT365 | SMT339 `visibility/foreign-private-access` | It also reports private module symbols. |
| SMT366 | SMT340 `complexity/inline-call-argument` | Set `style.call_argument_kinds` to keep the former scope: `[await]` for SMT340 alone, `[comprehension, aggregate]` for SMT366 alone. |

The SMT326, SMT357/358 and SMT339/365 merges can report more findings when the
old config enabled only one half. Review them or narrow the scope wherever
the surviving rule offers an option.

## 0.11.1 to 0.12.0

0.12.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The two
new reviews require explicit selection. See the
[changelog](../CHANGELOG.md#0120---2026-11-16).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.12.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.12.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.12.0]` for isolated Python hooks,
   `rev: v0.12.0` for source hooks and `uvx --from smelt-cli==0.12.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`
   and the agent skill with `smelt skill install --force`. Preserve local skill
   edits first and retain `--destination` for a custom installation. Run
   `smelt check --show-hints --fail-on warning`, plus the project's tests and
   other checks, before relying on changed/staged comparisons.

3. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT366](https://github.com/mathisarends/smelt/blob/v0.12.0/docs/rules/SMT366.md) | `rules: {comprehension-in-call-argument: hint}` | List, set and dict comprehensions passed directly to calls |
   | [SMT367](rules/complexity/excess-private-definitions.md) | `rules: {excess-private-definitions: hint}` | Modules above `structure.max_private_definitions` (default 12) |

   Repairs remain manual. SMT366 skips generator expressions and conditional
   or repeated expression contexts; preserve callable lookup and argument
   evaluation order when naming intermediate collections. SMT367 counts private
   top-level classes, functions and PEP 695 aliases, lists constants separately
   and does not infer cohesion or safe extraction. Closest-package limits,
   including zero, are supported; setting a threshold alone does not enable it.

## 0.11.0 to 0.11.1

0.11.1 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. Existing
package policies now also check discovered tests and `conftest.py`, including
configured test roots inside source packages. See the
[changelog](../CHANGELOG.md#0111---2026-11-16).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.11.1'
   # or: python -m pip install --upgrade 'smelt-cli==0.11.1'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.11.1]` for isolated Python hooks,
   `rev: v0.11.1` for source hooks and `uvx --from smelt-cli==0.11.1 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`
   and the agent skill with `smelt skill install --force`. Preserve local skill
   edits first and retain `--destination` for a custom installation.

3. Run `smelt check --show-hints --fail-on warning`, plus the project's tests
   and other checks. Review previously missed test imports for public entry
   points (SMT107), configured bundling thresholds (SMT108), and existing package
   re-exports when SMT319 is enabled. Repair imports according to the existing
   package policy. No new setting or automatic rewrite is introduced; SMT109's
   `count_tests` opt-in remains unchanged.

## 0.10.0 to 0.11.0

0.11.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The four
new rules require explicit selection or package policy. See the
[changelog](../CHANGELOG.md#0110---2026-11-16).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.11.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.11.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.11.0]` for isolated Python hooks,
   `rev: v0.11.0` for source hooks and `uvx --from smelt-cli==0.11.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`
   and the agent skill with `smelt skill install --force`. Preserve local skill
   edits first and retain `--destination` for a custom installation. Run
   `smelt check --show-hints --fail-on warning`, plus the project's tests and
   other checks, before relying on changed/staged comparisons.

3. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT110](rules/complexity/excess-module-imports.md) | `structure.max_module_imports: 10` | Distinct direct imports across project packages; choose a threshold for your project |
   | [SMT363](rules/complexity/excess-comprehension-steps.md) | `rules: {complex-comprehension: hint}` | Excessive iteration clauses, conditional elements and compound filters |
   | [SMT364](rules/complexity/excess-constructor-decisions.md) | `rules: {constructor-logic: hint}` | Constructor decisions above `structure.max_constructor_decisions` (default 2) |
   | [SMT365](https://github.com/mathisarends/smelt/blob/v0.11.0/docs/rules/SMT365.md) | `rules: {cross-module-private-attribute: warning}` | Private member accesses through known project receivers owned by another module |

   Repairs remain manual. SMT110 exempts package initializers and declared
   composition roots by default; `module_import_exempt: []` includes them.
   SMT363 supports `structure.max_comprehension_loops`; preserve generator
   laziness when rewriting. SMT364 excludes nested helper bodies and supports
   a zero decision limit. SMT365 skips unknown receiver types and ambiguous
   inheritance; `structure.private_attribute_boundary: package` permits
   cooperation within the immediate package. Closest-package overrides apply.

## 0.9.0 to 0.10.0

0.10.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The two
new rules require explicit selection. See the
[changelog](../CHANGELOG.md#0100---2026-11-16).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.10.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.10.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.10.0]` for isolated Python hooks,
   `rev: v0.10.0` for source hooks and `uvx --from smelt-cli==0.10.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`
   and the agent skill with `smelt skill install --force`. Preserve local skill
   edits first and retain `--destination` for a custom installation. Run
   `smelt check --show-hints --fail-on warning`, plus the project's tests and
   other checks, before relying on changed/staged comparisons.

3. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT361](rules/modeling/parallel-record-fields.md) | `rules: {parallel-record-fields: hint}` | Declared sequence fields of one instance paired with `zip` |
   | [SMT362](rules/idioms/loop-invariant-collection.md) | `rules: {loop-invariant-collection: hint}` | Repeated membership-set comprehensions over proven immutable inputs in passive `for` loops |

   Repairs remain manual. Review whether parallel fields represent records or
   deliberate column storage before restructuring them. Preserve guards, empty
   loops and evaluation order when moving lookup collections. SMT362 initially
   recognizes tuple literals and explicit immutable tuple/frozen-record inputs
   using local standard-library dataclasses and plain field types; Pydantic
   snapshots and `Annotated` fields remain outside its inference limits.

## 0.8.0 to 0.9.0

0.9.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The thirteen
new rules require explicit selection or package policy. See the
[changelog](../CHANGELOG.md#090---2026-11-16).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.9.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.9.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.9.0]` for isolated Python hooks,
   `rev: v0.9.0` for source hooks and `uvx --from smelt-cli==0.9.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`
   and the agent skill with `smelt skill install --force`. Preserve local skill
   edits first and retain `--destination` for a custom installation. Run
   `smelt check --show-hints --fail-on warning`, plus the project's tests and
   other checks, before relying on changed/staged comparisons.

3. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT348](https://github.com/mathisarends/smelt/blob/v0.34.0/docs/rules/layout/missing-interface-docstring.md) | `rules: {missing-interface-docstring: hint}` | Abstract and Protocol method contracts without docstrings |
   | [SMT349](rules/modeling/dataclass-field-mutation.md) | `rules: {stateful-dataclass: hint}` | Dataclasses that mutate their fields after construction |
   | [SMT350](https://github.com/mathisarends/smelt/blob/v0.25.0/docs/rules/idioms/missing-broad-except-reason.md) | `rules: {missing-broad-except-reason: hint}` | Broad exception handlers without an explanatory comment |
   | [SMT351](rules/modeling/missing-dataclass-option.md) | `structure.contracts.<name>: {match: app, dataclass_options: [slots]}` | Dataclasses missing required `frozen`, `slots` or `kw_only` options |
   | [SMT352](rules/complexity/duplicate-function.md) | `rules: {duplicate-function: warning}` | Matching module-level function implementations within a root package |
   | [SMT353](rules/modeling/prefer-project-base-class.md) | `structure.contracts.<name>: {match: app, bases: {pydantic.BaseModel: app.core.Options}}` | Direct inheritance from an outside base with a project replacement |
   | [SMT354](rules/modeling/prefer-domain-exception.md) | `structure.contracts.<name>: {match: app, errors: {base: app.errors.AppError}}` | Builtin exceptions raised instead of the project hierarchy |
   | [SMT355](rules/modeling/duplicate-class-name.md) | `rules: {duplicate-class-name: warning}` | Public top-level class names repeated within a package |
   | [SMT356](rules/idioms/duplicate-narrowing-assert.md) | `rules: {duplicate-narrowing-assert: warning}` | Attribute narrowing assertions repeated across methods |
   | [SMT357](rules/modeling/implicit-duration-unit.md) | `rules: {missing-duration-unit: warning}` | Numeric duration names without a unit suffix |
   | [SMT358](https://github.com/mathisarends/smelt/blob/v0.9.0/docs/rules/SMT358.md) | `rules: {prefer-named-duration: warning}` | Literal durations in supported sleep, timeout and clock expressions |
   | [SMT359](rules/complexity/forbidden-nested-conditional.md) | `rules: {nested-conditional-expression: hint}` | Conditional expressions nested in result branches |
   | [SMT360](rules/modeling/mutable-field-in-frozen-dataclass.md) | `rules: {mutable-field-in-frozen-dataclass: warning}` | Mutable container fields on frozen dataclasses |

   Repairs remain manual. Preserve exception behavior and duration units when
   changing interfaces. Review ownership and caller aliases before replacing
   mutable containers: `Mapping` alone does not freeze a dictionary, and a
   mapping proxy needs a defensive copy to isolate it from the caller. Preserve
   lazy evaluation when expanding nested conditional expressions. Follow each
   rule's documented inference limits before treating a finding as a defect.

## 0.7.0 to 0.8.0

0.8.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The five
new rules require explicit selection or package policy. See the
[changelog](../CHANGELOG.md#080---2026-11-14).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.8.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.8.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.8.0]` for isolated Python hooks,
   `rev: v0.8.0` for source hooks and `uvx --from smelt-cli==0.8.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`
   and the agent skill with `smelt skill install --force`. Preserve local skill
   edits first and retain `--destination` for a custom installation. Run
   `smelt check --show-hints --fail-on warning`, plus the project's tests and
   other checks, before relying on changed/staged comparisons.

3. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT343](rules/visibility/redundant-private-delegate.md) | `rules: {redundant-private-delegate: hint}` | Methods that only forward unchanged arguments to an exclusive private helper |
   | [SMT344](rules/idioms/redundant-name-alias.md) | `rules: {redundant-name-alias: hint}` | Module aliases that only repeat a class or function name |
   | [SMT345](rules/complexity/excess-positional-parameters.md) | `structure.contracts.<name>: {match: app, max_positional_parameters: 2}` | Parameters beyond the package limit must be keyword-only |
   | [SMT346](rules/typing/prefer-unquoted-annotations.md) | `rules: {prefer-deferred-annotations: hint}` | Quoted annotations that can use deferred evaluation |
   | [SMT347](rules/modeling/anonymous-tuple-record.md) | `rules: {anonymous-tuple-type: hint}` | Fixed tuple types with repeated element types or at least three fields |

   Repairs remain manual. Update callers when making parameters keyword-only;
   preserve callbacks with externally defined positional signatures. Before
   removing aliases or delegates, review external consumers and framework hooks.
   When adding an annotations future import, verify runtime annotation consumers.
   A repeated tuple shape does not prove that two records describe one concept.

## 0.6.0 to 0.7.0

0.7.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The six
new rules are opt-in. See the [changelog](../CHANGELOG.md#070---2026-11-14).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.7.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.7.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.7.0]` for isolated Python hooks,
   `rev: v0.7.0` for source hooks and `uvx --from smelt-cli==0.7.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json` and
   the agent skill with `smelt skill install --force` (preserve local edits
   first). Then run `smelt check --show-hints --fail-on warning`.

3. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT337](rules/typing/deprecated-async-contextmanager-return.md) | `rules: {deprecated-async-contextmanager-return: warning}` | `AsyncIterator` returns on `@asynccontextmanager` |
   | [SMT338](rules/typing/duplicate-literal-type.md) | `rules: {duplicate-literal-type: hint}` | Repeated multi-value `Literal` types |
   | [SMT339](rules/visibility/foreign-private-access.md) | `rules: {private-symbol-import: warning}` | Production access to private project symbols |
   | [SMT340](rules/complexity/inline-await-argument.md) | `rules: {await-in-call-argument: hint}` | Awaited results passed directly as arguments |
   | [SMT341](rules/modeling/str-enum-value-convention.md) | `rules: {str-enum-auto-values: hint}` | `StrEnum` values via `auto()` |
   | [SMT342](https://github.com/mathisarends/smelt/blob/v0.7.0/docs/rules/SMT342.md) | `rules: {str-enum-explicit-values: hint}` | `StrEnum` values as explicit strings |

   SMT341 and SMT342 enforce opposite conventions; enable at most one. All
   repairs remain manual.

4. Scripts parsing text or concise output: details are now labelled by name
   (`Suggested name: _hits`) and repair advice shared by several findings of one
   rule is listed once under "Repairs shared by several findings". Prefer
   `--format json` for automation; it is unchanged.

## 0.5.0 to 0.6.0

0.6.0 retains report schema 2, YAML version 1, grouped debt baseline version 2,
the default rule set and exit codes. No baseline rewrite is required. The six
new rules are opt-in. See the [changelog](../CHANGELOG.md#060---2026-11-08).

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.6.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.6.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.6.0]` for isolated Python hooks,
   `rev: v0.6.0` for source hooks and `uvx --from smelt-cli==0.6.0 smelt check`
   in CI. Run `prek install` after updating hooks. Source installs require
   Rust 1.88+ and a platform linker; wheels include the native client.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`.
   Review `smelt config show --sources`, then run
   `smelt check --show-hints --fail-on warning` and the project's hooks and tests
   before relying on staged checks or updating accepted debt. Keep the reviewed
   configuration; `init --maintainability` is a starter, not a migration command.

3. Install the bundled agent skill with `smelt skill install`. To refresh an
   existing copy after upgrading, use `smelt skill install --force`; this replaces
   local edits and obsolete references. Preserve customizations first and use
   `--destination` for a custom skill location. See [CLI](cli.md#agent-skill).

4. Adopt the new reviews deliberately:

   | Rule | Activation | Review |
   | --- | --- | --- |
   | [SMT331](rules/layout/file-name-convention.md) | `structure.file_naming.yaml_extension: yaml` (or `yml`) | Canonical YAML extensions |
   | [SMT332](https://github.com/mathisarends/smelt/blob/v0.6.0/docs/rules/SMT332.md) | `structure.file_naming.compose_basename: compose` (or `docker-compose`) | Canonical Compose basenames |
   | [SMT333](https://github.com/mathisarends/smelt/blob/v0.37.0/docs/rules/idioms/prefer-callable-instance.md) | `rules: {prefer-callable-instance: hint}` | Single public instance method |
   | [SMT334](rules/layout/misplaced-private-constant.md) | `rules: {private-class-constant: warning}` | Private literal class constants |
   | [SMT335](rules/visibility/prefer-private-symbol.md) | `rules: {internal-public-attribute: warning}` | Public data without external use |
   | [SMT336](rules/layout/redundant-module-name.md) | `rules: {redundant-module-name: hint}` | Module filenames repeating package context |

   Filename, symbol and placement repairs remain manual. Review imports,
   inheritance, framework contracts and consumers outside the analysis scope
   before renaming or moving code. Hidden YAML files and dotted Compose variants
   are included when file-naming policy is enabled; exclusions still apply.

### Information-hiding selection

Existing rule configurations keep their behavior. To adopt the complete policy,
replace the individual SMT316/SMT320/SMT335/SMT429/SMT430 entries with
`information-hiding: warning`, retaining any desired individual exceptions beside
it. If your previous selection omitted some members, adopting the group enables
them too. Public APIs used only by tests are included. Codes, inline suppressions
and debt fingerprints do not change; no baseline rewrite is required.

`smelt init --maintainability` writes this group in new configurations, which adds
SMT320 and SMT335 to its former review selection. Existing configurations are not
rewritten. Catalog/report rule metadata gains an additive `groups` list.
See [information-hiding scope and precedence](rule-selection.md#information-hiding).

## 0.4.0 to 0.5.0

0.5.0 retains report schema 2, YAML version 1, the default rule set and exit
codes. The eight new checks are opt-in. Debt baseline writes change format, and
SMT321 debt identities need review. See the
[changelog](../CHANGELOG.md#050---2026-11-02) for all release details.

### Upgrade checklist

1. Update local, hook and CI installations together before rewriting a baseline:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.5.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.5.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.5.0]` for isolated Python hooks,
   `rev: v0.5.0` for source hooks and `uvx --from smelt-cli==0.5.0 smelt check`
   in CI. Run `prek install` after updating hooks.

2. Refresh the editor schema with `smelt config schema > .smelt.schema.json`.
   Run `smelt check --show-hints --fail-on warning` and inspect stored debt with
   `smelt debt --show` before pruning or re-recording it. Review unscoped SMT321
   debt explicitly; pruning does not accept current findings.

3. Adopt new rules deliberately through `rules` or `--select`: [SMT324](rules/modeling/prefer-str-enum-discriminator.md),
   [SMT326](https://github.com/mathisarends/smelt/blob/v0.5.0/docs/rules/SMT326.md), [SMT327](rules/pydantic/prefer-secret-type.md), [SMT328](https://github.com/mathisarends/smelt/blob/v0.40.0/docs/rules/dishka/redundant-provider.md),
   [SMT329](rules/layout/callee-before-caller.md), [SMT330](rules/api/misplaced-dunder-all.md) and [SMT431](rules/tests/nondeterministic-data.md).
   Activate [SMT325](https://github.com/mathisarends/smelt/blob/v0.5.0/docs/rules/SMT325.md) with a package contract's
   `module_docstrings: require`. These new checks do not rewrite code.

### Grouped debt baselines

New `smelt debt` and `smelt debt --prune` writes use grouped JSON version 2;
version-1 files remain readable, but older Smelt versions cannot read version 2.
Pruning upgrades assessed debt without accepting new findings and retains debt
for inactive rules. Report JSON schema 2 and configuration version 1 stay unchanged.

SMT321 fingerprints now distinguish enclosing functions. Existing fingerprints
without that identity require review and explicit re-recording; `--prune` removes
them without accepting current findings. This prevents an old violation in one
function from hiding a newly introduced violation in another. Use `smelt debt
--show [PATHS]` to inspect stored debt without rewriting it. See
[adoption](adoption.md#grouped-baselines-and-inspection).

### Changes in findings

With `bundle_imports_at: 2`, [SMT108](rules/api/excess-package-import-paths.md) now reviews mixed package
facade and implementation imports and includes missing export proposals. Bundling
advice is withheld when the proposed caller/facade edges close a known runtime
import cycle. Existing enabled policies can therefore produce different findings.

## 0.3.0 to 0.4.0

0.4.0 retains report schema 2, YAML version 1, the default rule set and exit
codes. SMT321, SMT322 and SMT323 are opt-in. Custom rule implementations need
the import migration below. See the
[changelog](../CHANGELOG.md#040---2026-11-01) for all release details.

### Upgrade checklist

1. Update installation, dependency, hook and CI pins together:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.4.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.4.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.4.0]` for isolated Python hooks,
   `rev: v0.4.0` for source hooks and `uvx --from smelt-cli==0.4.0 smelt check`
   in CI. Both published hooks now run on every commit, including policy-only
   changes. Keep `always_run: true` for local hooks, then run `prek install`.

2. Custom rule implementations must import and inherit `smelt.rules.base.Rule`
   instead of `BaseRule`. Annotations referring to the former structural `Rule`
   protocol must use `smelt.rules.base.RuleContract`. Stable SMT codes and
   diagnostic identities are unchanged.

3. Refresh the editor schema with `smelt config schema > .smelt.schema.json`.
   Review the effective policy with `smelt config show --sources`, then run
   `smelt check --show-hints --fail-on warning` before relying on staged checks
   or replacing accepted debt. Resolve any new SMT901 reports by using known
   SMT codes or prefixes in inline suppressions.

4. Adopt new capabilities deliberately: [shared configuration](configuration.md#shared-local-policy)
   uses `extends`; [SMT321](rules/idioms/fallback-on-falsy-value.md), [SMT322](rules/complexity/excess-attribute-depth.md) and
   [SMT323](rules/modeling/forbidden-class-affix.md) require rule selection. SMT321 rewrites require both
   `--fix` and `--unsafe-fixes`; review intentional falsy defaults first. SMT322
   and SMT323 never rename symbols or rewrite navigation.

### Configuration filenames

`smelt init` now creates `smelt.yml`. Existing `smelt.yaml` files continue to
work, and `init --force` updates an existing file in place. If both filenames
exist in one directory, `smelt.yml` takes precedence; use `--config` to select
the other file explicitly. Cached and staged checks use the same preference.

### Changes in findings and review evidence

Report schema 2 and YAML version 1 are retained. Shared-helper grouping and
cycle/helper context add metadata without replacing individual findings. The
default cycle scopes and rule activation are unchanged. Unused new configuration
options do not change existing policy hashes.

Unknown inline suppression identifiers now produce SMT901 instead of silently
doing nothing. Inline comments use SMT codes/prefixes; YAML and CLI also accept
rule names. Existing recognized suppression identities are unchanged.

Literal lazy-export tables require a matching guarded `importlib` forwarding
handler. Supported `__all__` declarations are literal names or sorted/list/tuple
of that table. Arbitrary handler code, table mutation/escape, shadowed forwarding
operations and a `.pyi` export alone do not verify a runtime API. This evidence is
shared by visibility reviews, facade export review and canonical ownership.
This identifies symbol ownership; it does not infer dynamic import execution.
Layer/cycle analysis retains its existing explicit import graph, and SMT319
retains its direct static re-export requirement. Dynamic loading remains an
analysis limit; no new routing advice or architecture exemption is introduced.
See [configuration](configuration.md) for the optional ownership and cycle keys.

## 0.2.0 to 0.3.0

0.3.0 changes the JSON check-report contract. Existing YAML configurations keep
`version: 1`; the default rule set and exit codes are unchanged. SMT109 and SMT320
require deliberate adoption. Read the [changelog](../CHANGELOG.md#030---2026-11-01)
for the complete release details.

| What changed | What to do |
| --- | --- |
| JSON check and error documents use `schema_version: 2` | Update consumers before upgrading CI; see the example below. |
| JSON coverage is compact by default | Add `--show-coverage` if a consumer needs roots, policies, Python targets, ordering barriers or the per-file inventory. |
| Visibility boundaries are shared through `usage_scopes` | Resolve each finding's `expected.usage_scope_index` against the report-level array. |
| Text groups related ordering findings and omits empty details | Use JSON for structured consumers, or `--format concise` for one line per finding. |
| Existing checks recognize more evidence | Review the findings changes below before replacing accepted debt. |
| New facade and module-symbol reviews | Adopt their settings separately if useful; neither rewrites code. |

### Upgrade checklist

1. Update JSON consumers as described below, then update every installation pin
   together: project dependency and lockfile, isolated hook dependencies, Git hook
   tags and CI commands. For a tool installation:

   ```bash
   uv tool install --upgrade 'smelt-cli==0.3.0'
   # or: python -m pip install --upgrade 'smelt-cli==0.3.0'
   smelt --version
   ```

   Use `additional_dependencies: [smelt-cli==0.3.0]` for an isolated Python hook,
   `rev: v0.3.0` for a source hook, and
   `uvx --from smelt-cli==0.3.0 smelt check` in CI. Run `prek install` after updating
   hooks. See the complete [integration examples](integrations.md).

2. Refresh the local editor schema from the configuration directory:

   ```bash
   smelt config schema > .smelt.schema.json
   smelt config show
   ```

   Keep the reviewed YAML. `init --maintainability` is a starter for new configs;
   do not use `init --force` to migrate an existing policy.

3. Run a full review before relying on staged or changed-only results:

   ```bash
   smelt check --show-hints --fail-on warning
   smelt check --format json --show-coverage > smelt-report.json
   ```

   Exit `1` means findings meet the selected threshold; exit `2` means a usage,
   configuration or analysis error. Inspect these results before recording or
   pruning debt. Existing SMT codes and debt identities remain valid.

4. Stage the intended changes, run `smelt check --staged --fail-on warning`, then
   run the project's hooks and tests. Full CI checks still enforce the whole
   adopted policy.

Python 3.12+ remains required; use an interpreter that can parse your project's
syntax. Wheels include the native client for Linux x86_64/aarch64, Windows x86_64
and macOS x86_64/aarch64. Source installs, including Git-based hooks, require
Rust 1.88+ and a platform linker. This requirement was introduced in 0.2.0.

### JSON report consumers

Before, schema 1 embedded visibility boundaries in each finding:

```python
scope = finding["expected"].get("usage_scope")
```

Schema 2 stores each distinct boundary once. A consumer that supports both
released formats can normalize it as follows:

```python
def usage_scope(report, finding):
    version = report["schema_version"]
    if version not in (1, 2):
        raise ValueError(f"Unsupported Smelt report schema: {version}")
    expected = finding.get("expected") or {}
    if version == 1:
        return expected.get("usage_scope")
    index = expected.get("usage_scope_index")
    return None if index is None else report["usage_scopes"][index]
```

The index is zero-based; `0` is valid. The array is absent when there are no
usage scopes. Error documents also use schema 2 and retain `status: error` and
`error`; handle them before iterating findings. For coverage details, change:

```bash
smelt check --format json --show-coverage
```

`--show-coverage` restores the full coverage payload; it still emits schema 2 and
does not restore embedded usage scopes. JSON retains every ordering finding even
when text groups them. SARIF remains 2.1.0 and exposes shared visibility boundaries
under `runs[].properties.usageScopes`. Scope, comparison metadata, configuration
warnings and exit thresholds remain available. See [Reports](reports.md).

### Adopt the new reviews

For a project with an `app.browser` package, merge these entries into the existing
configuration, adjusting the package name:

```yaml
rules:
  internal-public-module-symbol: warning  # SMT320

structure:
  contracts:
    browser-api:
      match: app.browser
      export_at: 3                       # SMT109; minimum 2 outside importers
      count_tests: false                 # true also counts discovered tests
```

[SMT109](rules/api/missing-facade-export.md) reviews widely imported implementation names missing
from a package facade. Its default severity is `hint`, so use `--show-hints` to
see it. Review ownership and initialization before adding exports; a missing
cycle witness does not establish import safety.

[SMT320](rules/visibility/prefer-private-symbol.md) reviews public uppercase module assignments and PEP 695
type aliases without observed external use or public-signature evidence. Exports,
analyzed callers and public annotations preserve names. Excluded and external
consumers remain unassessed. Review the API before renaming. See the full
[source conventions](structure.md) for both rules and their limits.

### Changes in findings under existing policies

- SMT313 can report ordering opportunities previously blocked by builtin unions
  such as `str | bytes` on declared Python 3.10+ targets. Defaults, unknown types
  and namespace mutations retain conservative barriers. Python 3.12/3.13 forward
  references can still require `from __future__ import annotations`.
- SMT424/SMT425/SMT426 follow one directly executed, unambiguous local helper,
  including awaited async helpers. Outcome recognition can remove a hint; an
  unbounded wait hidden in a helper can add one. Async caller deadlines do not
  bound synchronous subprocesses. Further calls and imported helper bodies
  remain outside inference.
- Visibility reviews preserve members of classes exported through static facades
  and re-export chains. SMT429 distinguishes test-only function references from
  helpers also used internally. Fewer hints do not establish that code is unused.
- Multiline suppression comments now follow their logical statement. Exceptions
  on individual imported names stay local; inspect changed suppression findings.
- Overlapping test roots use the most specific root. SMT108/SMT109 thresholds
  choose the most specific matching package pattern; equally specific conflicting
  settings are configuration errors. Consolidate those settings if needed.

## 0.1.x to 0.2.0 or later

Apply the [configuration migration table](configuration.md#breaking-change-migration)
first. Removed `review_*`, assertion/private-import switches, binary helper
conventions and `ordering.enabled` become errors. Enable fixed checks by name
under `rules`; ordering options alone do not enable SMT313. Configuration stays
`version: 1`, and stable SMT codes remain aliases.

Then apply the 0.3.0 report migration above. For upgrades from before 0.1.4, also
review the [activation changes](../CHANGELOG.md#014---2026-10-29): import cycles
and unclassified-module hints require explicit selection.
