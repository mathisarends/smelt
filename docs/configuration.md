# Configuration and inheritance

Use `smelt.yml` for project configuration. `smelt init` creates it by default.
`smelt.yaml` is also supported. With both names in one directory, automatic
discovery picks `smelt.yml`.

| Key | Root | `extends` base | uv member | How policy resolves |
| --- | --- | --- | --- | --- |
| `version` | Required after composition | Optional | Optional | Use `5` in every file that declares a version. |
| `extends` | Local files | Local files | Unavailable | Bases apply first, in the listed order. A path is relative to the file declaring it. |
| [`extensions`](project-rules.md) | Static declarations and [rule packs](project-rules.md#load-a-rule-pack) | List replaces earlier lists | Unavailable | Local files live under `.smelt/`. Sync `package:` sources and enable each rule in `rules`. |
| `project` | Roots, package selection, workspace, exclusions | Optional defaults | `exclude` only | Root source/test roots apply inside each member. Member exclusions add to the root exclusions. |
| `rules` | Shared rule settings | Optional layer | Member settings | Base, root, member, then closest applicable `overrides` entry. A member gives a reason to disable an inherited rule. |
| `style` | Shared source conventions | Optional defaults | Member conventions | A member inherits root values option by option. Changing an inherited value requires a reason. |
| `overrides` | Root-owned packages | Optional entries | Member-owned packages | The closest matching package that sets an option wins. |
| `style.forbidden_names`, `style.file_naming` | Workspace-wide | Optional defaults | Inherited | Apply from the root throughout the workspace. |
| `architecture.features`, `layers`, `shared`, `composition_root`, `wiring`, `cross_feature` | Root-owned packages | Optional defaults for the root | Member-owned packages | Each project declares its own local layout. |
| [`architecture.third_party`](architecture.md#third-party-libraries) | Root-owned packages | Optional entries for the root | Member-owned packages | Declared at the root, it closes the layers of every member. Each member lists its own libraries. |
| `architecture.packages` | Package APIs of root-owned packages | Optional entries for the root | Package APIs of member-owned packages | Each applicable package API constrains its callers. |
| `architecture.members`, `architecture.import_graph`, `architecture.canonical_exports` | Workspace-wide | Optional defaults | Unavailable | The root governs member boundaries, graph options and canonical exports. |
| `tests` | Workspace-wide | Optional defaults | Inherited | Apply from the root throughout the workspace. |
| [`docs.allow`](#permitted-markdown-files) | Workspace-wide | Optional list | Inherited | Globs are relative to the project root. |
| [`docs.prose_budgets`](#document-word-budgets) | Workspace-wide | Optional defaults | Inherited | File globs are relative to the project root. |
| `ignore` | Shared ignores | Optional defaults | Member-relative paths | Member ignores add to root ignores. |

In the `extends` chain, mappings usually merge and lists replace unless they use `extend`. Each `rules`
map is a layer. A reasoned style option replaces the entire inherited option,
including any previous reason. Workspace members inherit root policy directly.
The root and each member own their internal architecture.

Each rule has the same `family/finding` name in YAML, CLI selection, `explain`,
diagnostics and JSON. Set it to `on` to enforce it or `off` to disable it.
A [family](rule-selection.md#families) or `ALL` can only be set to `off`.
Every finding fails the check. For existing projects, see the
[upgrade guide](upgrading.md#upgrade-to-yaml-version-5).

## Permitted Markdown files

List the Markdown files the project keeps. Every other `.md` file is an error,
so an agent cannot leave an `IMPLEMENTATION_SUMMARY.md` behind.

```yaml
docs:
  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/quickstart.md, "docs/guides/*.md"]
```

A nonempty list enables [docs/forbidden-document](rules/docs/forbidden-document.md).
The globs work like those of the budgets below. A name permits one page, so a
new page needs a new entry. A glob permits every page in its folder. Exclude
generated or vendored directories with a reasoned `project.exclude` entry.

A project adds its pages to the list of a base:

```yaml
extends: [.smelt/base.yml]
docs:
  allow: {extend: [docs/quickstart.md, docs/errors.md]}
```

## Document word budgets

Set a maximum word count for each kind of document.

```yaml
docs:
  prose_budgets:
    README.md: 400
    AGENTS.md: 150
    "docs/**/*.md": 400
```

A nonempty map enables [docs/excess-document-words](rules/docs/excess-document-words.md).
Use project-relative file paths. `README.md` matches only the root file,
`docs/*.md` matches direct children, and `**/SKILL.md` includes the root
and all subdirectories. Quote globs that start with `*`. If several patterns
match, the smallest limit wins, so an entry for one page cannot raise the limit
of its folder. To change an inherited limit, set the same pattern. Limits are nonnegative integers. Zero permits
only an empty file or whitespace. The supported wildcards are `*` (within a
segment), `?` (one non-separator), `**` (across segments) and `**/` (zero
or more directories). Brackets and braces are configuration errors.

A full check fails when a locally declared budget matches no file after
`project.exclude`. Inherited budgets can cover files a project does not have.
A matching but less restrictive budget still counts as used. Files without
a matching budget remain unlimited unless you enable the coverage rule below.

Each file contributes only its own whitespace-separated words, including
headings and front matter. Code blocks in `.md` files do not count,
so examples stay free. A table counts the words in its cells. For example, a `CLAUDE.md` containing only
`@AGENTS.md` counts as one word. To limit the total including imported
instructions, configure the separate [instruction budget](agent-workflow.md#budget-the-instruction-files).
That budget counts code blocks too, because an agent loads them. Both checks can run together.

### Markdown coverage

Select pages independently of the budget patterns so new pages can reveal
gaps. This project checks all guides but sets a budget only for the first series.

```yaml
docs:
  markdown: [README.md, "docs/**/*.md"]
  prose_budgets:
    README.md: 1500
    "docs/0*.md": 800
rules:
  docs/missing-document-budget: on
```

[docs/missing-document-budget](rules/docs/missing-document-budget.md) reports
`docs/20-routers.md`. Add a suitable budget or use a reasoned `ignore` for a
deliberately unlimited file. Declaring budgets alone leaves this rule off.

The rule defaults to all `.md` files outside project exclusions. `docs.markdown`
narrows just this check. Explicit file budgets and instruction budgets
keep their own paths. `smelt context docs/20-routers.md --guide` shows the
limits for a page, even one that does not exist yet.

## Version 5

Use `version: 5` for new projects. To convert a previous configuration, see
the [upgrade guide](upgrading.md#upgrade-to-yaml-version-5). The
[architecture guide](architecture.md#layer-placement-and-permissions) explains
how to assign modules and set permissions.

The following policy applies one package requirement to two packages and
sets a shared convention with a more specific exception.

```yaml
version: 5
project:
  root_packages: [app]
  exclude:
    "build/**": Generated wheels.
architecture:
  packages:
    - match: [app.orders, app.billing]
      required: [models, service]
overrides:
  - match: [app.orders, app.billing]
    style: {reexports: all, future_annotations: when-needed}
  - match: app.orders
    style: {reexports: alias}
```

Both packages keep `future_annotations: when-needed`. Only `app.orders` uses
`reexports: alias`. Smelt resolves each option and rule independently. The
closest package wins, then the pattern with more literal segments, then the
later entry. All applicable API boundaries still constrain callers. With
`extends`, use named maps when a child should amend individual entries. An
override or package list replaces the corresponding list from a base.

## Git and project exclusions

In a Git checkout, Smelt skips untracked files ignored by the repository's
`.gitignore` files, including those in subdirectories. New files are checked
before `git add`. A tracked file stays eligible even under an ignored directory.
Nested Git checkouts have their own inventory. Global Git excludes and
`.git/info/exclude` have no effect. Outside Git, Smelt uses its normal directory
walk. Staged checks read only the index.

Use `project.exclude` for deliberate exceptions such as versioned test fixtures.
If `.gitignore` contains `build/`, you can omit `build/**` unless the index
contains files there. On a full check,
[`meta/redundant-exclusion`](rules/meta/redundant-exclusion.md) points to the
matching ignore file and line.

## A small Python project

For a project containing `src/harnessed/` and `tests/`:

```yaml
# yaml-language-server: $schema=.smelt.schema.json
version: 5

project:
  root_packages: [harnessed]
  source_roots: [src]
  test_roots: [tests]

rules:
  layout/definition-order: on
  idioms/bundled-instance-assignment: on
  visibility/prefer-private-symbol: on
  tests/missing-outcome-check: on
  tests/vacuous-assertion: on
  tests/unbounded-wait: on
  tests/missing-await-assertion: on
```

Choose rules explicitly after reviewing `smelt rules --unconfigured --counts`.
The visibility review includes APIs used only by tests. See
[visibility reviews](rule-selection.md#information-hiding).
`smelt init` infers an architecture draft. Overwriting a config requires `--force`.

For a flat package, use `source_roots: ['.']`. Root packages can be omitted and
discovered from the source roots. Namespace packages and uv workspace roots are
supported; loose standalone scripts are outside package selection. Source rules
also work without tests. Test roots name the tests that provide review evidence.

Larger projects use the same rule map and add their `architecture` policies.
These conventions do not assign architecture roles: `--strict-coverage` separately
requires every discovered production source to have an architecture policy or a
reasoned exclusion.

## Shared local policy

To share the conventions maintained with Smelt, see
[Smelt Policy](policy.md). `smelt policy sync` writes
the managed base to `.smelt/base.yml`. You can also maintain
your own base files as shown below.

Independent projects can share explicit policy through `extends`. Each
project still has its own configuration and `--config` invocation.
For one policy across a uv workspace, see [uv workspaces](#uv-workspaces)
instead:

```yaml
# .smelt/base.yml (a policy fragment; no project selection is required here)
version: 5
rules:
  architecture/import-cycle: on
  tests/unbounded-wait: on
```

```yaml
# runtime/smelt.yml
extends: ../.smelt/base.yml
project:
  source_roots: [src]
  test_roots: [tests]
architecture:
  features: {root: runtime_extension.features}
rules:
  architecture/uncovered-source: on
```

Run `smelt check --config runtime/smelt.yml` from the repository root, or
`smelt check` from `runtime/`; both select the same project and paths.

- `extends` names one base or a list of bases. A base is a relative local file
  path, resolved from the file containing it. Listed bases
  apply in order, so a later base overrides an earlier one and the file itself
  overrides both. A base may extend other bases, up to 32 files deep. Missing
  files, inheritance cycles, a base listed twice, invalid YAML and duplicate
  YAML keys are configuration errors. There is no remote loading or automatic
  cascading discovery. To share your own base between repositories, commit a copy
  of the file in each of them.
- Mappings merge recursively. Explicit child values win. Lists replace the entire
  inherited list, including `[]`. `{extend: [...]}`
  [adds to a list of checks](#adding-to-an-inherited-list) or to `docs.allow` instead; other allowances,
  exclusions and ignores never append. `smelt config show`
  [names the inherited entries](#inspecting-the-resolved-policy) a list drops. An empty mapping leaves inherited keys in place. Scalars and `null`
  replace inherited values; the result must satisfy the field's type.
- Defaults, package discovery and cross-field validation run on the complete
  effective configuration. A fragment need not declare `project` or `version`,
  but the combined result must declare `version: 5` and `project`. The editor
  schema permits fragments; Smelt checks required fields after composition.
- **All project paths use the selected project's directory**, including inherited
  source/test roots, project exclusions, test globs and `ignore.paths`.
  For example, inherited `source_roots: [src]` means `runtime/src` above, even if
  written in the repository-level base. Only the `extends` reference itself uses
  its declaring file as the anchor. Dotted module patterns are unchanged.
- Each file has its own `rules` map. A later named setting can replace an
  earlier setting. A family or `ALL` can disable matching rules. Smelt still
  rejects invalid states, unknown names and attempts to bypass strict coverage.
- **A base can enable a rule before the project declares its policy.** The
  rule stays [dormant](#dormant-rules) until the policy exists. It then uses
  the settings from the base.
- An inline style setting with `{value, reason}` replaces the whole option.
  Update the reason when replacing the option in a later file.

With `extends: [../.smelt/base.yml, ../team.yml]`, `../.smelt/base.yml` applies
first, then `../team.yml`, then the file itself:

| Setting | `../.smelt/base.yml` | `../team.yml` | `smelt.yml` | Result |
| --- | --- | --- | --- | --- |
| `style.forbidden_names` | `[utils, helpers]` | | `[misc]` | `[misc]`: a list replaces |
| `style.forbidden_class_affixes` | `[Base, Impl]` | `{extend: [Api]}` | | `[Base, Impl, Api]`: `extend` adds |
| `style.imports` | `{style: relative}` | `{max_relative_level: 2}` | | both keys: mappings merge |
| `tests/misplaced-test` | `on` | | `off` | `off` |
| `visibility/prefer-private-symbol` | `on` | `visibility: off` | `on` | `on` |

`smelt config show --sources` names the file behind each effective value.

### Adding to an inherited list

`extend` adds entries to the list of a base, so a file names only its own:

```yaml
# .smelt/base.yml
style:
  forbidden_names: [utils, helpers]

# smelt.yml: forbids utils, helpers and manager
extends: [.smelt/base.yml]
style:
  forbidden_names: {extend: [manager]}
```

New entries follow the inherited ones in the written order. An entry that the
list already has stays where it is. These lists accept `extend`:

| List | An entry adds |
| --- | --- |
| `architecture.import_graph.cycles` | A scope that must stay free of cycles |
| `docs.allow` | A Markdown file the project keeps |
| `docs.markdown` | Files that need a budget |
| `project.forbidden_directories` | A forbidden directory name |
| `style.dataclass_options` | A required dataclass option |
| `style.forbidden_class_affixes` | A forbidden prefix or suffix |
| `style.forbidden_names` | A forbidden module name |
| `style.third_party_reexports` | A library whose facade imports are checked |
| `tests.forbidden_mock_paths` | Test files that must not mock |

Every entry of these lists adds a check, except in `docs.allow`: each project
keeps its own pages, so it names them beside the shared ones. Other lists that permit something, such as
`ignore`, `project.exclude` and the lists in `architecture.third_party`, have to be written whole,
so that a file shows every exception it relies on. A package override or a
workspace member has no base to extend and writes its complete list too.

- Without an inherited list, `extend` is a configuration error: the base is
  missing from `extends` or does not set the option.
- The four `style` options that accept `{value, reason}` accept
  `{extend: [...], reason: ...}`. Without `reason`, the inherited reason stays.
- A later file can extend the result again, or replace it with a plain list.

### Dormant rules

Some rules check a policy that only a project can declare. A base can still set
them for every project:

```yaml
# .smelt/base.yml
rules:
  modeling/prefer-domain-exception: on
```

A project without `style.errors` extends this base unchanged, and the rule is
dormant. The first declaration enables it without an entry under `rules`.

```yaml
# smelt.yml
extends: [.smelt/base.yml]
style:
  errors: {base: app.errors.AppError}
```

| Situation | Result |
| --- | --- |
| A package override or a workspace member declares the policy | The rule applies there |
| Several bases set the rule | The last one decides, as for every rule |
| The project turns the rule or its family `off` | The rule is off, also after the policy is declared |
| The project, a member or an override sets the rule itself without its policy | A configuration error, because that entry has no effect |

`smelt rules --all` and `smelt explain` show a dormant rule as `needs policy`,
`smelt check --select` reports that it was not evaluated, and `smelt context`
gives no instruction for it.

### Updating version 5 files

Run `smelt config migrate` to preview [layer changes](upgrading.md#split-inline-layer-settings),
renamed, split and removed rule selectors, and editor schema updates across
local bases, the root and workspace members.
`smelt config migrate --write` validates the combined result before writing.
Review collisions and any inline suppressions separately.

For versions 1 through 4, follow the [upgrade guide](upgrading.md#upgrade-from-040-to-041)
before running the current CLI. See the [billing example](billing.yml) for a
layered project using version 5.

### Rule parameters

Put each limit with the rule it controls. A first parameter-only entry at the
root enables its rule. A change to the threshold alone preserves the inherited
state, including `off`. Test parameters apply project-wide.

```yaml
rules:
  complexity/excess-positional-parameters: {max: 0}
  modeling/anonymous-dict-return: {state: on, min_keys: 4}
  tests/missing-skip-reason: {state: on, reason_pattern: 'PROJ-\d+'}
  tests/duplicate-test-double: {min_modules: 3}
  tests/inline-cleanup: {repeated_cleanup: {min_tests: 3}}
  tests/unbounded-wait: {polling_loops: true}
  tests/independent-case-loop: {exception_loops: true}

overrides:
  api:
    match: billing.adapters.http
    style:
      imports: {style: relative, max_relative_level: 2}
    rules:
      modeling/anonymous-dict-return: {min_keys: 5}
```

The API package keeps the rule enabled and changes its threshold to five
keys. Other packages still use four. For the default import depth write
`style: {imports: absolute}` or `style: {imports: relative}`.

### Inspecting the resolved policy

`smelt config show` prints the resolved root policy. Each rule active across
the project appears with its state and parameters, including rules with no
explicit entry. A comment identifies the source.

```yaml
rules:
  architecture/unknown-layer: on  # default
  complexity/unused-definition: on  # base: .smelt/base.yml
  modeling/duplicate-class-name: on  # project: smelt.yml
  tests/misplaced-test: on  # policy: tests.layout in smelt.yml
```

| Source | The rule is active because |
| --- | --- |
| `default` | it is on in every project |
| `policy` | the named option declares the policy it checks |
| `base` | a file listed in `extends` sets its entry |
| `project` | the project's own `smelt.yml` sets or changes its entry |

The source is the last file that changes the state, parameters or reason.
If a base enables `tests/inline-cleanup` and the project sets
`repeated_cleanup: {min_tests: 2}`, the project owns the resulting entry.
Replacing a mapping with a plain state drops the inherited parameters.

An entry that only repeats what it inherits does not change the output. Compare the output before and after removing entries to confirm that a shorter
file is equivalent. Rules that run only in a package or workspace member are not
listed; `smelt rules --all` shows them as `scoped`.

`smelt config show` does not compare the configuration with the project's
code, so it also prints a policy whose `overrides` pattern matches no package.
`smelt check` and `smelt context` reject such a pattern. Run `smelt check` after
changing the policy, even if the resolved output is the same.

A list replaces the inherited one, so a project that wants to add an entry can
drop others by accident. The first lines name every inherited entry that is
missing from the effective list and the base it comes from:

```yaml
# style.forbidden_class_affixes in smelt.yml drops Abstract, Impl from .smelt/base.yml
```

This is information only: `smelt check` does not report it. Use
[`extend`](#adding-to-an-inherited-list) to keep the inherited entries.

An extended list is printed in full. A comment names the entries each file adds,
without those that the base already has:

```yaml
# style.forbidden_names extends .smelt/base.yml with manager from smelt.yml
```

[Dormant rules](#dormant-rules) are not in the list of active rules. A comment
names each one and the policy it waits for:

```yaml
# modeling/prefer-domain-exception (enabled in .smelt/base.yml) is dormant until style or a package override sets errors, including {}
```

Use `--format json` for structured output. JSON has no comments, so add
`--sources` to read the sources there. It prints `config`, `sources` (bases
first, then the root and member files), `origins` (explicit YAML key locations
and their declaring files), `rule_selectors` (matches for broad selectors) and
`rule_sources`: the `source` of each listed rule and, except for defaults, the
deciding `key` and `file`. A workspace adds `workspace_members` containing the
settings from each member file. For a rule entry,
`origins` and `rule_sources` name the same file; `origins` omits an entry that
only repeats a default or a declared policy. A key below an entry, such as
`rules.tests/inline-cleanup.repeated_cleanup`, names the last file that sets that
key. `dropped_entries` lists the `key` and `file` of
each such list with the missing `entries` and their `base`. `extended_lists` lists
the `key` of each extended list and its `entries`, each with the `file` that
declared it first. `dormant_rules` lists
the `rule`, `file` and `waits_for` of each dormant rule. Defaults and
discovered package names have no declared origin. Use
`smelt context PATH --verbose` to see which values, rules and reasons govern a particular
module, including a planned path. It names dropped entries too, and
`smelt context PATH --format json` has the same `dropped_entries`.

Every check reloads policy inputs before analysis reuse. Staged checks read every
base from the captured Git index, never from unstaged working files; bases
must therefore be staged and inside the repository. Editing a base invalidates dependent
staged results, including when the project YAML itself is unchanged. `--changed`
and `--staged` continue comparing old and new source under the same effective
current/index policy. Run a full check to inventory findings after changing policy.
An explicit check path naming any loaded base widens that project's check to
the whole project. It does not automatically run other project configurations.
The maintainer evaluation runner records every policy input's SHA256 in
`config_inputs` and rejects a comparison if a base changes during evaluation.

## uv workspaces

A uv workspace is checked as one project: one analysis, one import graph and one
report. Cross-member usage therefore counts, so a function in `packages/core`
that only `services/api` calls is not reported as unused. The root config
declares the workspace and the shared policy:

```yaml
# smelt.yml (workspace root, next to the pyproject.toml with tool.uv.workspace)
version: 5
project:
  workspace: uv
  test_roots: [tests]
style:
  future_annotations: when-needed
rules:
  complexity/excess-positional-parameters: {state: on, max: 3}
  tests/missing-outcome-check: on
architecture:
  members:
    "services/*": {may_depend_on: ["packages/*"]}
    "packages/*": {may_depend_on: []}
```

- `tool.uv.workspace.members` and `exclude` in `pyproject.toml` select the
  members. Smelt does not keep a second list.
- Root `source_roots` and `test_roots` apply inside every member. A member
  contributes those that exist, for example `services/api/src` and
  `services/api/tests`. Without `source_roots`, each member uses `src/` if it
  holds a package and otherwise the member directory itself. Test roots at the
  workspace root, such as end-to-end tests in `tests/`, are included too. Root
  source roots count only when the root `pyproject.toml` has a `[project]`
  table, because uv then treats the root as a member.
- Top-level package names must be unique across members. `root_packages`
  defaults to every member's packages; an explicit list narrows them.

Set a common package layout in the workspace root and enforce it with
[layout/workspace-layout-convention](rules/layout/workspace-layout-convention.md).

```yaml
project:
  workspace: uv
  workspace_layout: src
rules:
  architecture/undeclared-member-dependency: on
  layout/workspace-layout-convention: on
```

With `src`, a member at `services/backend` places its top-level package at
`services/backend/src/backend/`. With `flat`, the same package belongs at
`services/backend/backend/`. The check compares each selected top-level package
with the member's directory name. For the root project it uses `project.name`
from `pyproject.toml`. A name such as `core-lib` becomes `core_lib` in the import
path. For a workspace with both layouts, omit `source_roots` during migration so
Smelt discovers packages in both types of members.

Keep each member's architecture and exceptions in its own `smelt.yml`. A member
without this file still inherits the shared root settings.

```yaml
# services/api/smelt.yml
rules:
  typing/redundant-future-annotations: {state: off, reason: Legacy forward references.}
  visibility/prefer-private-symbol: on
  complexity/excess-positional-parameters: {max: 2}
architecture:
  packages:
    http: {match: api.http, public: ['.']}
ignore:
  - {rule: tests/excess-patches, paths: [tests/legacy/**], reason: Migrating.}
project:
  exclude: [{path: src/api/generated/**, reason: Generated client.}]
```

- **Allowed keys:** `version`, `project.exclude`, `style`, `overrides`, `rules`,
  `ignore` and `architecture`. The graph policy, member boundaries and canonical
  exports are configured at the root. A member cannot
  set `extends`, `tests` or other `project` keys. Smelt
  reports each of these as an error that names the member file.
- **Paths are member-relative.** `ignore.paths` and `project.exclude` paths are
  resolved from the member directory.
- **`rules` apply by path** to the member's sources and tests. The root's
  setting comes first, then the member's, then the closest style override.
  See [rule precedence](rule-selection.md#workspace-members).
- **`style` options apply to the member's source packages.** A more specific
  `overrides` entry lives in the same member file.
- **Package API and style matches stay with their owner.** Write
  `architecture.packages` and `overrides` in the config of the project
  that owns the matching packages. Anchor member patterns to an owned top-level
  package, such as `api.*`.

`smelt check` from a member directory, or with `--config services/api/smelt.yml`,
loads the workspace root and checks only that member. Run `smelt check` at the
workspace root to include every member. A `smelt.yml` or `smelt.yaml` in a
subdirectory of a member or in an undeclared directory produces a configuration
diagnostic. Members cannot disable strict coverage.

### Member architecture

A member's `architecture` describes its own features, layers and boundaries:

```yaml
# services/api/smelt.yml
architecture:
  features: api.features
  shared: [api.common]
  layers:
    domain: []
    application: [domain]
  third_party:
    application: [httpx]
```

- Root layers and features govern packages owned by the root project. A member
  declares its own architecture, including when it shares a layer layout with
  another member. An empty or omitted architecture leaves the member without local
  layers. Strict coverage still checks its sources.
- Every module it names (`features`, `shared`, `composition_root`, `layer_modules`,
  `wiring`) must lie inside the member's own packages. Layers without features
  span the member's packages, not the whole workspace.
- A member lists its own [libraries](architecture.md#third-party-libraries). Without a
  `third_party` map its layers may import every library, unless the root or one of its
  bases declares one: then they may import none.
- Local layer, feature, shared and wiring rules judge dependencies between
  packages of the same owner. Third-party policies apply to imports by that
  owner's layers. Between owners, use `architecture.members` for dependency
  allowlists. Package APIs and import graph checks can use the workspace graph.
- `architecture.import_graph` (which imports count) and `architecture.members`
  (boundaries between members) are set once in the workspace root.
- `smelt context TARGET --verbose` for a member feature or path shows the member's layers. In
  strict coverage mode, architecture/uncovered-source and architecture/unclassified-module use the architecture that governs each
  module, and `coverage.member_architectures` lists the packages each member
  architecture governs.

Test options remain in the root.

### Reasoned member exceptions

Keep shared style in the root, internal architecture in each member, and
boundaries between members in root `architecture.members`. A member may enable
a rule with `on`. Disabling an inherited rule requires a nonempty `reason`.

```yaml
# packages/legacy/smelt.yml
rules:
  complexity/excess-constructor-parameters:
    state: off
    reason: The vendor SDK fixes the constructor signatures.
```

This applies to member `rules` and rules in member package overrides. The
winning selector must supply the reason. A reason on a broader family cannot
justify a separate decision on a specific rule. Blank reasons are invalid.
Strict coverage cannot be disabled in a member. Inspect the source and reason
with `smelt config show --sources`.

A member that changes an inherited source convention must use a nonempty inline
reason beside `value`. This applies to scalar, list and mapping-valued
options. A rule's `max` in member `rules` refines the limit for the member and
needs no reason. Member `style` inherits root conventions, and `overrides` inherits
any matching member value before falling back to the root. A matching value or
an option left open by the surrounding policy needs no reason.
Root style also accepts the inline form. Existing `reasons` maps can still
be read. `smelt context TARGET --verbose` shows the effective value, source and reason.

```yaml
# packages/legacy/smelt.yml
style:
  future_annotations:
    value: allow
    reason: The legacy API still exports runtime-evaluated annotations.
overrides:
  generated:
    match: legacy.generated
    style:
      dataclass_options:
        value: []
        reason: The generator owns dataclass decorators in this package.
```

`style.forbidden_names`, `style.file_naming` and
`architecture.canonical_exports` are root-only.

### Forbid directories by name

List the directory names a project does not want:

```yaml
project:
  forbidden_directories: [examples]
```

[layout/forbidden-directory](rules/layout/forbidden-directory.md) reports every
directory with that name at any depth, also outside the source and test roots and
without Python files. The setting is root-only and covers all workspace members.
Permit one location with an
[`ignore`](#where-an-exception-belongs) entry, for example `paths: [tests/examples]`.

### Workspace initialization

Run `smelt init` in a uv workspace root to write a root config and a config in
each discovered Python member. Smelt drafts a local layout when it can infer layers, features,
shared code or a composition root. The commented `architecture.members`
example uses the workspace's member globs and pre-fills the observed target
members. Review the allowed targets before enabling it.
Keep packaging declarations in `pyproject.toml`; architecture/undeclared-member-dependency checks those separately.

Root source roots are omitted so each current or future member uses its own
`src/` directory or flat package layout automatically. Test roots cover `tests`
and `test` inside every member. Non-Python and excluded members are skipped.
Drafts need review before adopting strict coverage.

Use `smelt init --member packages/new` to draft just one declared Python member
under an existing `project.workspace: uv` root. The path is workspace-relative.
The root config and other member configs are preserved. Existing `.yml`/`.yaml`
filenames are respected. Without `--force`, any existing target refuses the
entire write before the root config or member configs change.
With `--force`, ordinary workspace init overwrites all generated config targets;
with `--member`, only that member's target is overwritten. With `--schema-file`,
an editor schema is replaced only when identified as Smelt-generated.

### Boundaries between members

Keep internal layers in each member and declare dependencies between members in
the root `smelt.yml`:

```yaml
architecture:
  members:
    "services/*": {may_depend_on: ["packages/*"]}
    "packages/*": {may_depend_on: []}
```

This enables [architecture/member-boundary](rules/architecture/member-boundary.md).
The keys and allowances are workspace-relative path globs, using `*`, `**` and
`?`; `.` names the root project. Every key and every allowance must match at
least one analyzed member (or `.`); a glob that matches nothing, such as a typo,
is a configuration error rather than a boundary that silently checks nothing.
A source member matching no key is unrestricted.
If several keys match, their allowances combine. Imports inside the same member
always pass. Member-local wiring or shared roles do not bypass these boundaries.
Only direct production imports count, regardless of `architecture.import_graph.transitive`;
`TYPE_CHECKING` imports follow the root `architecture.import_graph.type_checking` setting.

`project.workspace: uv` also enables
[architecture/undeclared-member-dependency](rules/architecture/undeclared-member-dependency.md).
A production import of another member
requires a declaration in the importing member's `project.dependencies` or
`project.optional-dependencies`. If the root's member boundary forbids the import,
architecture/undeclared-member-dependency advises removing or moving it. Distribution names come from `[project].name`,
independently of Python package names; for example package `core` can belong to
distribution `core-lib`:

```toml
# services/api/pyproject.toml
[project]
name = "web-api"
dependencies = ["core-lib"]

[tool.uv.sources]
core-lib = {workspace = true}
```

An entry in `tool.uv.sources` alone does not declare a dependency. Sources in the
root apply to all members, and a member's source for a dependency replaces the
root's entry. Workspace sources and local paths must identify the imported
member; an explicit source elsewhere does not supply it. Local source paths are
relative to the file declaring them. Without a source entry, a matching
distribution name counts as declared; Smelt does not validate uv's resolver setup.
Names are normalized, and all marker/extra branches count without evaluating the
analyzer's environment. Development groups and test imports are outside architecture/undeclared-member-dependency.
Members with dynamic dependencies or missing project metadata are skipped rather
than guessed. Invalid static requirements or unreadable metadata are analysis errors.
Only a direct import requires a direct declaration.

Both rules support selection, ignores and suppressions.
They run on the shared import graph even when members declare different internal
architectures. JSON findings add `member`: the member directory, `.` for workspace
root files, or `null` outside a workspace or without a file location.
`smelt check --statistics member` counts findings per member.
the default grouping remains per rule. `--show-coverage` includes
`coverage.member_boundaries`, the effective root allowlists.

## Options and package exceptions

### Where an exception belongs

Choose the narrowest mechanism that states why the code differs:

| Mechanism | Use it for | Scope |
| --- | --- | --- |
| `project.exclude` | Code that should not be analyzed at all, such as generated clients | Path globs, optional reason |
| `ignore` | Findings of a rule that do not apply to some files or modules | Path globs or modules, any rule, required reason |
| `overrides` | Different conventions, active rules or limits for a package | Package `match`, source rules and style options |
| `# smelt: ignore[family/rule] -- reason` | A deliberate exception at one place, or at a few with the same reason | One statement, from its own line or the line above it |
| [Debt](adoption.md) | Accepted existing findings you plan to fix | Recorded findings; new ones still fail |

`ignore` and `overrides` are separate on purpose. `ignore` hides
findings and always needs a reason. `overrides` changes the policy that
applies to a package and can also enable a rule there. Use `ignore` for test
files; package overrides cover only production modules. An override needs a
package: a `match` that names a single module is an error. To turn a rule off in
one module, use `ignore` with `modules` or `paths`.

An `ignore` entry for a file also hides every later finding of its rule there.
[meta/prefer-inline-suppression](rules/meta/prefer-inline-suppression.md) therefore
reports an entry that names single Python files and covers at most three places, and
prints the comment that replaces it. Smelt Policy enables the rule. These
exceptions stay in YAML:

- a directory or a wildcard, or more than three places with one reason;
- findings without a line, such as a file name or a document budget;
- limits for a whole module, such as `complexity/excess-module-imports`. Their finding
  sits at the first import or definition, so an unrelated line above it would
  detach a comment;
- `layout/forbidden-comment`, which accepts no comment as an exception.

Findings an `ignore` entry hides are counted, apart from inline exceptions. The
summary reads `11 ignored by policy` next to `4 suppressed`, and JSON reports
carry `summary.ignored`. `--show-coverage` or `--verbose` lists each entry with
the findings it hid and its reason; JSON lists them in `coverage.ignores` with
`--show-coverage`. Each entry has a total `ignored` and an `ignored_by_path`
map of actual project-relative paths to counts, including for module patterns
and globs. A finding counts once, on the first entry that matches it.
A zero count alone does not establish that the entry is unused. Some entries
exclude evidence for another rule without hiding a reported finding.
`--changed`, `--staged` and path-limited checks analyze the whole project and
count the same findings as a full check of the selected rules. After a complete
check, `meta/unused-suppression` reports an entry that hid nothing, such as one
whose paths match no file. If an entry is in use, the rule reports each of its
paths and modules that hid nothing, such as `gone.yaml` in
`paths: [Bad-Name.yaml, gone.yaml]`. When two patterns cover the same finding,
both count as used. Limited checks do not judge entries. Neither do
checks that skip the entry's rule or a rule it depends on:

| Entry for | Also needs |
| --- | --- |
| `meta/uncovered-package-facade` | `api/prefer-facade-import` |
| `api/prefer-facade-import` | `meta/uncovered-package-facade`, which leaves out the callers of the entry |
| `meta/missing-rule-policy` | the enabled rules it checks for a policy |

A rule that is off in the configuration is not needed.

In a uv workspace, a member can be missing from the analysis, for example because
its package is not in `project.root_packages`. Then an entry is judged only when
both hold:

- Its paths and modules cannot match a file of that member. A path that starts
  with a wildcard, such as `**/api.py`, can.
- Its rules look at one file at a time. Entries for rules that read imports,
  definitions in other modules or tests are not judged.

`--show-coverage` and `--verbose` name the entries that were not judged, the
members and why they are missing. JSON reports them in `coverage.unjudged_ignores`.
A package under `project.exclude` with a reason does not count as missing, because
the exclusion holds for every check. Neither does a member without Python sources.

API ownership can be stated separately from export-frequency review:

```yaml
architecture:
  canonical_exports:
    app.error.types.FeatureError: app.FeatureError
  packages:
    errors:
      match: app.error
      min_importers_to_export: 3
```

Both names must resolve to the same analyzed symbol through bounded static
re-export chains. The target must actually be public, including `__all__` when
declared. Missing, conflicting and unverifiable ownership is a config error,
even when api/missing-facade-export is not selected. Without an ownership declaration, existing
api/missing-facade-export behavior is retained. Declaring one owner prevents duplicate facade advice
for that symbol; it does not make other internal aliases public or exempt imports
from layers, package APIs or cycle checks. No callers or exports are
rewritten. Review the existing export paths before adding another API declaration.

Cycle analysis can separately select exact module edges and annotation participation:

```yaml
architecture:
  import_graph:
    cycles: [modules]
    type_checking: include
    type_checking_cycles: ignore
```

This retains annotation imports in dependency-boundary checks while excluding
them from cycle graphs. Defaults remain `cycles: [features, layers, siblings]`
and `type_checking_cycles: include`; `include` respects the global `type_checking`
setting. Existing scopes aggregate architecture nodes and can form cycles without
a connected concrete module cycle. Runtime witness
edges mean outside `TYPE_CHECKING`, including deferred imports, and do not prove
eager import-time failure.

Fixed patterns need no additional policy. Real parameters stay with their concept:

```yaml
overrides:
  ordering-options:
    match: harnessed
    style:
      ordering:
        constants_exempt: true
        fix: off
  supported-integrations:
    match: harnessed.integrations
    rules:
      visibility: off
      layout/misplaced-static-helper: off
  strict-core:
    match: harnessed.core
    rules:
      visibility/prefer-private-symbol: on

tests:
  assertion_helpers: [tests.assertions.assert_response]
  timeout_helpers: [tests.timing.deadline]
  quality_exclude: ['tests/generated/**']
```

`ordering` contains options, not activation. Enable `layout/definition-order` in
`rules`; public must precede private in any customized module/class category list.
Dependencies and execution barriers still take precedence over category order.
`fix: off` disables ordering writes; plain checks are always read-only.

Package `rules` use the same selectors and values as the project map. They apply
to findings originating in production modules of the matching package, including
test-only API findings located in production code. The closest enclosing package
entry wins for each rule. It can turn a rule on or off locally. Among ties,
the more literal pattern wins, then the later entry. Smelt rejects duplicate
keys in a rules map. Package settings cannot
disable strict coverage. Test-file and project rules are rejected in package
overrides; use reasoned `ignore.paths` for exceptions in test files. Rule metadata
exposes `scope` as `source`, `test` or `project`, and package completions show
only applicable source rules.

Architecture/interface policies and parameterized conventions such as import
style, required modules, mirror layout, forbidden mock paths and patch limits
describe what their rule checks. Declaring one enables its rule. An
explicit `off` disables it. Enabling
a rule whose required policy is missing is a configuration error. See
[rule activation](rule-selection.md#activation-and-precedence).

Source-convention options such as `future_annotations` or
`dataclass_options` can be set directly under `style` for the whole project and
overridden in `overrides`. Enable the matching rule in `rules`, or in the
override's `rules` to check only those packages; see
[project-wide options](source-conventions.md#project-wide-options-and-package-overrides).

A rule that counts something takes its limit as `max` in its own entry, for
example `complexity/excess-positional-parameters: {state: on, max: 3}`.
An entry in a style override's or member's `rules` may set only `max`; it keeps
the inherited state and refines the limit for those files. Families and
`ALL` take no `max`. See [limits](source-conventions.md#limits).

```bash
smelt check --select visibility/prefer-private-symbol,tests/unbounded-wait
smelt check --select layout
smelt explain tests/missing-await-assertion
smelt rules --format json
smelt config show
smelt context harnessed.core --format json
```

`--select` replaces normal selection. It accepts comma-separated names and
can be repeated. Explicit `off` settings still apply. A closer package entry
can re-enable a globally disabled rule. Strict coverage remains mandatory.
`context` reports effective rule states even for planned source files.

## Editor completion, hover and validation

By default, `smelt init` adds a modeline pointing to the schema published with
the installed release. Workspace roots and members use the same schema.
Use `--schema-file` for an unpublished checkout to generate the schema locally. Hover and
completion show what a rule reports, a bad/good example and repair advice;
`smelt explain <rule> --verbose` adds the rationale and analysis limits.
Completions show canonical problem names and allowed states. Unknown
names, old switches and invalid values are flagged. After updating Smelt, change
the version in the modeline.

The schema has no effect on checking or activation. For offline editing, write a
local copy beside the config instead; the modeline then names that file:

```bash
smelt init --schema-file             # in a new project
smelt config schema > .smelt.schema.json
```

For an existing YAML, add the modeline manually. A local path in the modeline is
relative to the config file. `init --schema-file` refreshes its own generated
schema and refuses to overwrite an unrelated file at that path.

- **VS Code / Cursor:** install Red Hat's YAML extension. The modeline associates
  the schema with the file. Other YAML Language Server clients can use the same
  comment. See the [language server's schema association documentation](https://github.com/redhat-developer/yaml-language-server#associating-schemas).
- **PyCharm / IntelliJ:** map the schema URL or a local `.smelt.schema.json` using the schema
  switcher or **Languages & Frameworks → Schemas and DTDs → JSON Schema Mappings**.
  See [YAML schemas in PyCharm](https://www.jetbrains.com/help/pycharm/yaml.html#json_schema).

The exported schema documents configuration shape. File existence, package
matches, aliases and architecture semantics are still validated by Smelt.

## Breaking-change migration

For current configuration and report formats, see [Upgrading Smelt](upgrading.md#upgrade-to-yaml-version-5).

Run `smelt config migrate` to preview version 5 layer and selector updates. Check the
[rule mapping](proposals/rule-catalog.md) before merging old exceptions.
The following table covers switches removed in earlier releases.

| Removed setting | Explicit rule |
| --- | --- |
| `ordering.enabled` or an implicitly activating `ordering` object | `layout/definition-order` |
| `instance_assignments: separate` | `idioms/bundled-instance-assignment` |
| `member_visibility: private-when-internal` | `visibility/prefer-private-symbol` |
| `static_methods: module-functions` | `layout/misplaced-static-helper` |
| `tests.forbid_private_imports` | `tests/private-access` |
| `tests.forbid_string_patch_targets` | `tests/string-patch-target` |
| `tests.require_assertions` | `tests/missing-outcome-check` |
| `tests.require_non_vacuous_assertions` | `tests/vacuous-assertion` |
| `tests.review_test_deadlines` | `tests/unbounded-wait` |
| `tests.review_case_loops` | `tests/independent-case-loop` |
| `tests.review_async_mock_assertions` | `tests/missing-await-assertion` |
| `tests.review_test_only_public_functions` | `visibility/prefer-private-symbol` |
| `tests.review_test_only_public_attributes` | `visibility/prefer-private-symbol` |

Former names `definition-order`, `prefer-private-module-function`,
`missing-test-assertion`, `vacuous-test-outcome`, `test-deadline`,
`independent-test-cases` and `async-mock-call-only` are replaced by the canonical
names above, consistently in rule configuration, `explain`, findings and reports.
The experimental `preset` field and `init --preset` are removed. Public Python rule
classes also use these concepts, such as `PublicDefinitionsFirst`,
`TestWithoutOutcomeCheck` and `AsyncMockWithoutAwaitCheck`.
The enriched Python schema entry point is
`smelt.engine.schema.config_json_schema()`; the config-model layer no longer
exports a catalog-aware schema function.

Visibility and test-quality checks remain static review aids. A public helper
without observed external use can still be a supported external API. Preserve
intentional exports and review callers before renaming; Smelt does not rename
APIs or extract helpers automatically. A clean check does not prove test quality.
