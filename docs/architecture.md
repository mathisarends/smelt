# Architecture as code

## A DDD layout


```yaml
version: 5
project:
  root_packages: [backend, agent]
  source_roots: [backend/src, libs/agent/src]
  test_roots: [backend/tests, libs/agent/tests]

architecture:
  features: backend.features
  shared: [backend.shared, backend.env]  # importable everywhere, imports no feature
  composition_root: [backend.main, backend.app]
  wiring: [backend.features.*.infrastructure.di]
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
    presentation: [application, domain]
  layer_modules:
    infrastructure: [backend.platform, agent]
  cross_feature:
    default: deny
    allow:
      session.presentation: [auth.presentation]
      orders.application: [catalog.domain, billing.domain]

tests:
  layout: mirror
  mirror: "{root}/{path}/test_{module}.py"
```

- **Layers** are found by name, in every feature and beside the features root:
  `backend.features.orders.domain` and `backend.domain` are both `domain`. `domain`
  must not import `infrastructure`.
- **Features** may only import each other through `cross_feature`. Declare
  [what each feature uses and offers](#feature-dependencies), or list exact pairs in
  `cross_feature.allow`. The string form
  in a list allows a layer pair for all features. A map names the importer on the
  left and all its allowed targets on the right. The reverse direction needs its own entry.
- **Central packages** with another name, such as a platform or a workspace library,
  belong in their layer's `layer_modules` list. The layer rules then apply between them and the features (a feature's domain
  must not import `backend.platform`), and they must not import features.
- **Features inside a layer**: `layer_modules` may include the features root, such as
  plugins in `app.plugins` under the `plugins` layer. Each feature keeps that layer and
  must not import another without `cross_feature.allow`. The root's initializer stays
  central and may re-export its features. Set `features.include_modules: true` to make
  direct child modules such as `app/plugins/skills.py` features too; by default only
  child packages are. A binding inside a feature package still takes precedence.
- **Wiring** modules (whole-segment `*` allowed) keep their feature and layer and may cross
  layer boundaries. Feature wiring may also cross feature boundaries. Composition roots,
  other wiring modules and their package facades may import declared wiring. Central or
  shared wiring keeps the prohibition on importing features.
- Every module should belong somewhere: an unclassified module is exempt from all
  layer and feature boundary checks, so architecture/unclassified-module reports it. Composition-root/wiring
  import restrictions and configured cycle checks still apply.

`smelt init` infers most of this: features, layers, shared and settings modules, the
composition root including an app factory (imported or named as a `"backend.app:app"`
server target), wiring patterns, central packages by name and
the mirror pattern the existing tests follow. Review it before adopting its findings.
It follows the names a composition root imports through package facades into their
definitions (`FEATURES = (chat.feature, ...)`); a module whose definition is built from
providers, such as a `feature.py` assembling `TelegramProvider`, becomes wiring, and the
config comment shows the chain. Merely importing framework types changes nothing. An
unclassified package only the root uses is proposed as a commented-out candidate with its
chain and confidence, never applied silently.
In a uv workspace it lists every declared member with the packages it found or why it
skipped it (`tool.uv.workspace.exclude`, no Python package); namespace packages without
`__init__.py` count under `src/` and where `tool.uv.build-backend` declares them.
Its starter policy allows every library and checks direct imports. To keep
frameworks out of the core, say
[who may import which library](#third-party-libraries).
Set `architecture.import_graph.transitive: true` to check indirect dependencies through
all reachable project modules, including helpers, facades and allowed layers:

```yaml
architecture:
  import_graph:
    transitive: true
  layer_root: app
  layers: {domain: []}
  third_party:
    domain: [pydantic]
```

A chain such as `app.domain.model → app.shared.utils → sqlalchemy` now violates
the domain's third-party policy even though its own imports look clean. A chain
through a module that may import the library is fine: whoever uses the adapter does
not need the library behind it. Layer,
cross-feature, shared and composition-root rules also check reachable targets.
Findings point at the originating import and include a deterministic shortest
chain; JSON includes the source line of every hop. Cycles terminate safely, and
`architecture.import_graph.type_checking: ignore` removes guarded imports at every hop.
Direct violations are not repeated as indirect ones for the same target.

One forbidden import in a low-level module makes every module that reaches it a
finding. The text and concise reports list direct findings first and show the
indirect findings of a rule under the direct finding of that rule whose import lies
on their chain, as `+1420 indirect findings through this import`; `--verbose` lists
them. An indirect finding without such a cause, such as a path of allowed imports
into a forbidden layer, stays listed on its own. The summary counts the direct
errors, and JSON keeps every finding and adds a `cause` group per direct finding.

This is a module-graph check: importing one name from a facade also makes the
facade's other imports reachable. A layer's target list and cross-feature
allowances must permit all reachable targets when transitive checking is enabled.
The package's public-entry-point contract ([api/forbidden-module-import](rules/api/forbidden-module-import.md)) still
allows intentional symbol re-exports. External packages are leaves; smelt does
not inspect their implementation. No `import-linter`
dependency or separate contracts are needed for these indirect checks.
Transitive checking remains off by default, including in starter policies.

Production edges include calls to an unshadowed builtin `__import__` and
`importlib.import_module` (including imported aliases) with a single absolute
string literal, positional or passed as `name=`. Existing policies can now
report these edges. A direct finding identifies the loader in `expected.loader`
and an indirect witness lists `expected.dynamic_imports`. A unique binding must
precede the call in the same or an enclosing suite. Star imports, rebinding
anywhere in the file and indirect loader references can prevent recognition.
With graph rules active, `check --show-coverage --format json` lists recognized
calls with computed targets, relative names, ambiguous arguments or missing
local modules under `coverage.unresolved_imports` when present. Such calls add
no edge. Smelt never executes the loader.

### Third-party libraries

`architecture.third_party` says who may import which library:

```yaml
architecture:
  features: app.features
  layers:
    domain: []
    infrastructure: [domain]
    presentation: [domain]
  third_party:
    everywhere: [pydantic]
    infrastructure: [httpx, sqlalchemy]
    presentation: [fastapi, fastapi_canon]
    # Callers use TokenIssuer.
    app.features.auth.infrastructure.jwt: [jwt]
    app.features.*.feature: [fastapi_canon.Feature]
```

| Key | Who may import the listed libraries |
| --- | --- |
| `everywhere` | Every layer. |
| A layer name | That layer, in addition to `everywhere`. |
| A dotted module | That module and the modules below it. The library is then reserved for them. |

A layer may import only what is listed for it. `third_party: {}` therefore allows no
library, and omitting the map allows all of them. Standard library imports are never
checked. Write `any` instead of a list to open a layer to every library that is not
reserved.

**Reserved libraries.** Listing `jwt` under a module keeps every other module away from
it, including shared modules and the composition root. A layer that lists the library
too may still import it. Other libraries stay open to modules outside the layers.
Only the import itself is checked, so any module may use the owner of the library
even with transitive checking on.

**Module keys.** A whole-segment `*` matches exactly one segment:
`app.features.*.feature` covers `app.features.orders.feature`, but neither
`app.features.feature` nor `app.features.orders.api.feature`.

**Parts of a library.** An entry covers everything below it: `yaml` includes
`yaml.events`, but not `yaml_tools`. The most specific entry decides, so only
`app.features.*.feature` may write `from fastapi_canon import Feature` above, although
`presentation` lists `fastapi_canon`. `import fastapi_canon as canon` stays allowed. To
restrict `canon.Feature()` itself, use a
[call rule](project-rules.md#restrict-where-a-call-is-allowed).

[architecture/forbidden-layer-dependency](rules/architecture/forbidden-layer-dependency.md)
checks the lists of the layers and
[architecture/forbidden-importer](rules/architecture/forbidden-importer.md) the reserved
libraries. Function-local imports and aliases count. Type-only imports follow the graph
setting. Explain an entry with a YAML comment when callers need to know what to use instead.

The map covers libraries only. To limit who imports a package of your own, declare its
[public entry points](#restrict-entry-points-by-consumer).

A misspelled library would switch its entry off. After a complete check, a library
listed for a module that matches no analyzed import, installed module
or declared dependency produces a configuration diagnostic, with a close match when
there is one. A name the project metadata or the environment knows stays
silent, so a policy can keep out a library nobody imports yet.
`--changed`, `--staged` and path-limited checks do not judge names.

In a uv workspace, an entry holds in the member that declares it. A root that declares
`third_party`, even as `{}` from a base, closes the layers of every member. Each member
then lists its own libraries.

### Keep optional extras out of startup

```yaml
architecture:
  optional_imports:
    extras:
      audio:
        entries: [app, app.cli]
        imports: [sounddevice]
```

Declare this policy at the project or workspace root to enable
[architecture/eager-optional-import](rules/architecture/eager-optional-import.md). Map each extra explicitly to its Python imports.
Distribution names do not reliably identify import roots. The check follows
unconditional imports and re-exports from the listed modules, independently
of the graph's transitive and type-only settings. It reports the first import
on a shortest path to each optional dependency. Import names that match
nothing are reported as for [libraries](#third-party-libraries).

When several extras protect the same public entry points, declare them once.
Use `add_entries` to extend the defaults or `entries` to replace them for
one extra. `smelt context TARGET --verbose` lists the effective entries per extra.

```yaml
architecture:
  optional_imports:
    default_entries: [app, app.plugins, app.testing]
    extras:
      models: {add_entries: [app.models.adapter], imports: [pydantic_ai]}
      mcp: {imports: [fastmcp, mcp, jsonschema]}
      tests: {entries: [app.testing], imports: [pytest]}
```

An extra needs at least one effective entry. Here `models` checks four,
`mcp` checks three and `tests` checks only `app.testing`.

Direct literal loader calls in expressions and assignments count. Other conditions,
fallbacks, deferred bodies and unresolved loaders are outside this analysis.

A lazy export runs as soon as an entry imports it by name. With this package,
`from app.api import draw` in `app.cli` loads `app.chart` at startup.
`import app.api` and a from-import of another name do not.

```python
# app/api/__init__.py
__all__ = ["draw"]


def __getattr__(name: str) -> object:
    if name == "draw":
        from ..chart import draw

        return draw
    raise AttributeError(name)
```

Smelt follows a leading `if name == "draw":` without `elif` or `else`, or a
`case "draw":`, whose body only imports and returns the name. `__all__` must be
a literal list with that name, and the module must not bind it elsewhere.
Tables of lazy names and calls to `import_module` are not followed.

Smelt does not simulate calls, implicit parent initialization or import order.
Keep smoke tests for package imports and CLI help in an installation without
the extra. Check the protected entries with `smelt context TARGET --verbose`.

### Restrict entry points by consumer

Migrate one caller at a time while the package still serves its existing clients.

```yaml
architecture:
  packages:
    accounts:
      match: app.features.accounts
      public: [".", application]
      public_by_consumer:
        app.features.reminders.**: ["."]
```

Reminders can use `from app.features.accounts import Recipients` even if the
facade re-exports that name. Importing `accounts.application` directly,
including `from app.features.accounts import application as api`, violates
[api/forbidden-module-import](rules/api/forbidden-module-import.md).
Other callers can still use either entry point.

A consumer is an exact module or a subtree ending in `.**`. Each list must
name exact entries already listed in `public`. Use `[contracts]` to select
a dedicated entry point or `[]` to deny access. All matching restrictions
apply together. They cannot expose private code or override symbol, layer
or feature limits. Use `smelt context TARGET --verbose` to inspect them.

### Restrict names on a public entry point

A public facade can serve multiple callers. Limit the names available to
one of them with [api/forbidden-symbol-import](rules/api/forbidden-symbol-import.md).

```yaml
architecture:
  packages:
    auth:
      match: app.auth
      public: [api]
      symbols:
        api:
          app.orders.presentation.**: [current_user]
```

The key must occur literally in `public` (use `.` for the package).
Each selector names an exact module or a subtree ending in `.**`.
Every matching list applies.
Unlisted consumers retain their existing access. The rule checks directly
resolved names before local aliasing, so `from app.auth.api import
CookieSettings as Settings` still requests `CookieSettings`. It follows
static re-exports and includes verified canonical ownership where available.
A module alias, submodule, star import, dynamic attribute or ambiguous
re-export provides no evidence of a particular symbol use. This check covers
production imports and respects the type-only setting. It never grants access
through another boundary. Inspect matching policies with `smelt context TARGET --verbose`.

### Review cross-feature permissions

Run `smelt check --show-coverage --format json` with architecture/cross-feature-import or meta/unused-allowance active.
Under `coverage.allowance_usage` each default-deny entry has a source file,
key and distinct importer/target pairs. Locations, resolved symbol names
and a shortest indirect path explain the matches. `also_allowed_by` lists
zero-based indexes in the same allow list. Two names on one edge count once.

- `used` means at least one match needs this entry.
- `overlapping` means every match has another permission. Review the selectors
  together. Removing all overlapping permissions can break valid imports.
- `unused` means no observed match. Enable `meta/unused-allowance: on`
  for [meta/unused-allowance](rules/meta/unused-allowance.md). Document planned access and review future
  uses before removing a permission. Smelt never removes it.
- `unassessed` covers partial, staged or changed checks, coverage gaps,
  excluded sources, omitted workspace members and unresolved imports in
  the governing architecture. Type-only edges follow the graph setting.

### Feature dependencies

Declare which features use each other and which layers each one offers.

```yaml
architecture:
  features: app.features
  layers:
    contracts: []
    application: [contracts]
    presentation: [application, contracts]
  cross_feature:
    dependencies:
      admin: [auth, users]
      auth: [users]
    exposes:
      auth: [presentation]
      users: [contracts, presentation]
```

An import between two features needs all three:

1. `dependencies` lists the target under the importing feature. The reverse direction
   and the dependencies of a dependency need their own entry.
2. `exposes` lists the target's layer.
3. `layers` lets the importing layer use that layer. The same layer is always allowed.

| Import | Result |
| --- | --- |
| `admin.application` → `users.contracts` | Allowed. |
| `admin.presentation` → `users.presentation` | Allowed, both are `presentation`. |
| `admin.application` → `users.presentation` | `application` must not import `presentation`. |
| `admin.application` → `users.application` | `users` does not expose `application`. |
| `users.application` → `admin.contracts` | `users` does not depend on `admin`. |

A finding names each missing condition and the entry that would permit the import.
`exposes` applies to every feature that depends on the target. Use `allow` to
limit a layer to one importer. A policy uses either `allow` or these two lists.

### Cross-feature allowances

`cross_feature.allow` lists exact layer pairs instead. The starter leaves it empty; declare
intended feature relationships explicitly. A global `application -> application` pair permits
that dependency between **every** feature.

`smelt context TARGET --verbose` describes the policy that applies to its target, including wiring and
composition-root exceptions, allowed libraries and direct/transitive coverage. It
accepts feature names, dotted module names and source paths, including planned `.py`
files under existing source packages. For a new feature, context projects the feature
and layer from the declared architecture and sets `feature_planned` in JSON. If a
syntax error prevents analysis, the briefing
is still available and its violation counts are marked unavailable (`violations: null`
and `analysis_error` in JSON). Central and wiring modules have explicit JSON flags.


## Layer placement and permissions

A layer is found by its name, so most layers need no placement:

| Layout | Where `domain` is found |
| --- | --- |
| `features: app.features` | `app.features.<feature>.domain` and `app.domain` |
| `layer_root: sdk` | `sdk.domain` |

`layer_modules` adds packages with other names:

```yaml
architecture:
  layer_root: sdk
  layers:
    kernel: []
    contracts: [kernel]
    application: [contracts]
  layer_modules:
    contracts: [sdk.errors, sdk.models]
```

Read each list from the importing layer to its permitted targets. Here
`application` may import `contracts`. It may not import `kernel` directly.
Layer order grants no access. Turning on `import_graph.transitive` also
checks reachable targets against each layer's list.

- A row grants only its listed targets. An empty list grants no access to
  other layers. In an extending policy, each list replaces the inherited row.
- `layer_modules` names fully qualified prefixes. The longest match wins.
- An explicit setting wins over the name. `shared` and `composition_root` do too.
- `feature_paths` gives a layer another path inside every feature, such as
  `presentation: api`. `root_paths` places a layer inside **each** root package of a
  layout without features.
- Each settings map uses names declared under `layers`.

### Classify feature package initializers

Use `feature_paths: {contracts: "."}` to give the feature package itself a layer.

```yaml
architecture:
  features: app.features
  layers:
    contracts: []
    application: [contracts]
  feature_paths:
    contracts: "."
  cross_feature:
    allow:
      reminders.application: [accounts.contracts]
```

This assigns `app/features/accounts/__init__.py` to `accounts.contracts`.
It leaves `app/features/__init__.py`, `accounts/feature.py` and direct
single-file features alone. Existing module bindings and sublayers still
apply. Use `smelt context app/features/accounts/__init__.py` to confirm
placement. The initializer's own imports must satisfy its layer policy too.

## Libraries and mixed package layouts

When a layer spans several packages, declare their fully qualified module names
in `architecture.layer_modules.<layer>`. A package prefix covers all descendants.
Use a more specific prefix for a subtree or file that belongs to a different layer.

```yaml
architecture:
  layers:
    values: []
    adapters: [values]
  layer_modules:
    values: [sdk.diagnostics, sdk.errors, sdk.error.types]
    adapters: [sdk.error, sdk.openapi]
```

Here `sdk.error.registry` inherits `adapters` from `sdk.error`, and
`sdk.error.types` belongs to `values`. A relative path is optional for layers assigned this
way. You can set both keys when a layer also has a repeated path inside features.
Explicit module bindings cover central code outside the feature grid and take
precedence over relative path matching. The most specific prefix wins, and
conflicting layers for the same prefix are rejected. A child assignment that
repeats its nearest parent's layer fails the check. Remove the redundant assignment.

To see which layer a planned file gets, run
`smelt context sdk/error/registry.py --format json`.
`layer_assignment` identifies the matching prefix, declaring file, config key
and whether the assignment was inherited. An inherited match needs no extra YAML.
When the new code belongs to another layer, add the narrowest intended prefix to
that layer's `layer_modules` list. Run `smelt check --strict-coverage`
to verify placement and import boundaries.

## Strict policy coverage


Enable `architecture/uncovered-source` in the root `rules`, or use
`smelt check --strict-coverage`, to fail when production source escapes package
selection or has no architecture role.
Folder names, layer names and frameworks come from your policy. Flat libraries,
feature-only architectures and custom layers work without adopting a DDD layout.
Outside uv workspaces, declare the relevant import roots in `source_roots`.
Unreadable or invalid workspace metadata is an analysis error in strict mode;
configured mode records discovery uncertainty and marks coverage incomplete.
The inventory discovers Python files independently of `root_packages`, under the
configured source roots and declared uv workspace members. Packaging exclusions
in `tool.uv.workspace.exclude` do not hide source from this inventory.

```yaml
project:
  root_packages: [backend, client]
  source_roots: [backend/src, libs/client/src]
  exclude:
    - path: "libs/client/src/client/generated/**"
      reason: "Generated SDK; regeneration and drift are checked separately."
rules:
  architecture/uncovered-source: on
```

Each discovered source has one status:

- `governed`: a declared layer, feature-only policy, shared, central, wiring or
  composition-root role applies.
- `facade`: a package initializer containing imports, documentation and package
  metadata, including guarded imports and the standard package-version lookup.
  Implementation functions and classes in an unclassified initializer are gaps.
- `unclassified`: analyzed source has no architecture role.
- `uncovered`: source exists outside the selected packages or is not an importable
  module. The diagnostic names its package and import root where possible.
  Loose scripts need a governed package or a reasoned tooling exclusion;
  `root_packages` selects package directories rather than individual Python files.
- `excluded`: an explicit project exclusion applies. Strict mode requires a
  `{path, reason}` entry with a nonempty reason; string globs remain supported in
  the default `configured` mode.

An import of excluded code targets the excluded module, not its parent package.
Boundary rules judge that import. Smelt reads nothing behind it, so no cycle or
indirect dependency runs through excluded code.

`coverage.complete` means every discovered production source has a policy, is a
package facade, or has a reasoned exclusion. It describes policy assignment;
`scope.rules` and `coverage.imports` describe the checks actually run. Correct
behavior still needs type checking and tests. Configured test roots, workspace
`tests/` and `test/` directories, hidden directories and environment/cache
directories are outside production discovery. Independent runtimes outside the
declared roots/workspace need their own configuration and check.

The normal JSON report includes counts and scan roots. Add `--show-coverage` for
the per-file inventory, including feature, layer, source root, policy references
and exclusion reason. Text output groups related missing files into one decision
while JSON retains every path. The text summary also reports incomplete policy
assignment in `configured` mode, which preserves the existing exit behavior.

Strict coverage findings (`architecture/uncovered-source`) remain errors even in `--changed`, path-scoped
and `--select` runs. Inline and configuration ignores cannot hide them.
Resolve the placement or document a deliberate project exclusion.

`smelt context <path> --format json` includes the file's coverage status and policy.
It also explains uncovered source discovered outside `root_packages`. A planned
path reports whether its placement has a role without claiming the file has been
analyzed. Run the strict check after editing.
