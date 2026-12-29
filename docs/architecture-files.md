# Architecture files

An architecture file separates three decisions. Which features collaborate?
Which layers may communicate across that boundary? Which entry points does
the receiving package expose?

## Start with one file

In `smelt.yml`, point `architecture` at a local file.

```yaml
version: 5
project:
  root_packages: [app]
architecture: .smelt/architecture.smelt
```

Write the following in `.smelt/architecture.smelt`. The package and layer
names belong to this example. Smelt assigns no special meaning to `contracts`,
`domain` or `features` as folder names.

```text
root app
features features

layers {
    contracts      -> []
    domain         -> []
    application    -> domain, contracts
    infrastructure -> domain, application, contracts
    presentation   -> application, contracts
}

between features {
    contracts      -> []
    domain         -> []
    application    -> contracts
    infrastructure -> contracts
    presentation   -> []
}

dependencies {
    orders   -> inventory
    checkout -> orders
}

public {
    feature * -> contracts
}

external {
    contracts      -> []
    domain         -> []
    application    -> pydantic
    infrastructure -> *
    presentation   -> fastapi, pydantic
}
```

Read an arrow as “may import from”. In `app.features.orders.application`,
`from app.features.inventory.contracts import Stock` satisfies all three
conditions. The following table abbreviates paths relative to `app.features`.

| Importer | Target | Result |
| --- | --- | --- |
| `orders.application` | `orders.domain` | Allowed within orders. |
| `orders.domain` | `orders.application` | Blocked by `layers`. |
| `orders.application` | `inventory.contracts` | Allowed by all three decisions. |
| `orders.application` | `inventory.contracts.queries` | Private descendant. |
| `orders.presentation` | `inventory.contracts` | No matching source layer in `between features`. |
| `checkout.application` | `inventory.contracts` | No direct feature dependency, even though checkout uses orders. |
| `returns.application` | `orders.contracts` | A new feature starts without dependencies. |

Run `smelt check` to check every source. `smelt context app.features.orders.application`
shows the applicable policy. `smelt config show --sources` shows the expansion
into the existing layer, package and cross-feature rules and their source files.
A rejected import points back to the relevant declarations where available.

## Placement and permissions

Start each row on its own line. A block with a single row can also fit on
one line. `#` starts a comment. Names are case-sensitive Python identifiers.
Write each block and each source once. The declaration order has no effect
on access. The reader accepts static declarations only.

Separate targets with commas. For a long list, end a line with a comma and
indent the remaining targets farther than the source.

```text
dependencies {
    checkout -> orders, inventory, payments,
                shipping, receipts
}
```

- `root app` sets the import prefix for relative names. Keep source discovery
  in `project`. Use a dotted root such as `company.app` for a nested package.
- `features units` makes the direct child packages of `app.units` features.
  `features .` places them directly under `app`. Omit the declaration for a
  flat layout.
- `layers` names each layer and the other layers it may import within a
  feature. Each name denotes a same-named child module or package. Same-layer
  imports are implicit. A feature can omit a layer.
- `between features` and `dependencies` must both grant an import. Missing
  rows and `[]` grant nothing. New features inherit the layer rules and
  receive no incoming or outgoing feature grants.
- `external` sets third-party access per layer. `[]` forbids third-party
  imports, `*` permits any, and a list permits only the named import prefixes.
  The standard library stays available. Omitted layers inherit their existing
  policy. Importer restrictions still apply.
- `transitive true` requests an additional reachability check. Direct imports
  alone are checked by default. Omit this setting to inherit the base policy.
  A workspace sets graph options in the root. `transitive false` explicitly
  selects direct checks.

### Packages and entry points

`public` restricts access from outside a matching package. It grants no
feature or layer permissions. Omitting it adds no visibility restriction.
Multiple applicable package boundaries all apply.

```text
public {
    feature *                -> contracts
    feature *.infrastructure -> .
    package platform         -> ., events, adapters.**
    package private          -> []
}

required {
    feature * -> contracts
}
```

`feature` selectors start at the configured features package. `package`
selectors start at `root`. A single `*` matches one path segment. On the right,
`.` exposes the selected package's own facade, `events` exposes exactly one
module or package, and `adapters.**` exposes the subtree. Use `[]` for an
entirely private package.

`feature * -> contracts` closes the whole feature to other entry points.
`feature *.contracts -> .` instead protects only the contracts package and
leaves sibling packages untouched. A feature may lack a public entry. Only
`required` demands that exact modules exist. Existing inline YAML keeps
`require_public: true` by default. The file reader sets it to `false` for
`public` declarations.

### Exceptions

To change one exact pair of layers, keep the direct feature relation in
`dependencies` and name both endpoints.

```text
exceptions {
    allow orders.presentation -> inventory.contracts
    deny checkout.infrastructure -> orders.contracts
}
```

Neither entry bypasses `public` or creates another feature dependency.
Duplicate, conflicting and redundant exceptions are errors.

### Composition and wiring

```text
composition {
    main
    bootstrap
}

wiring {
    features.*.register
    features.*.infrastructure.provider
    platform.*.provider
}

shared {
    common
}
```

A composition module may register a marked provider through the feature's
own visibility boundary. For example, `app.bootstrap` may import
`app.features.orders.register`. That module may import its own
`infrastructure.provider`. A direct import of `infrastructure.repository`
from bootstrap still fails under `feature * -> contracts`.

The paths in `composition` are exact modules. In `wiring`, `*` matches one
segment. With `features .`, a composition module such as `main.py` may sit
beside feature packages. A feature package cannot itself be a composition
module. A provider can connect its own layers. Foreign features still
require an allowed dependency and a public target. Central wiring cannot
import features. Ordinary modules cannot import wiring. Nested package
policies, consumer restrictions and assigned-layer third-party checks remain
in force. `shared` names shared module prefixes, which cannot import features.

Declaring either assembly role in the file sets `wiring_scope: feature`.
Inline YAML defaults to `wiring_scope: project` and retains its previous
provider and composition behavior.

## Projects without repeated features

```text
root toolkit

groups {
    api      = errors, models
    adapters = models.adapters
}

layers {
    api      -> []
    engine   -> api
    adapters -> api, engine
}

public {
    package models -> ., references
}
```

`groups` assigns explicit module prefixes to layers. The closest prefix
wins, so `toolkit.models.adapters.http` is in `adapters`. An unlisted layer
uses its own name below the root, here `toolkit.engine`. A group can include
`.` to bind the root package. For several top-level packages, use `root .`
and fully qualified group names. With a feature layout, groups can also bind
central packages outside the features container to the same layers.

## Keep other settings in YAML

The short path and the `file` field below use the same reader. Use `file`
when other policy settings belong beside the layer graph.

```yaml
architecture:
  file: .smelt/architecture.smelt
  import_graph: {transitive: true, cycles: [modules]}
  importers:
    httpx: {only: [app.clients.**]}
```

Keep each section in one place. For example, use `transitive` in the file
or `import_graph` in YAML. YAML may retain legacy assembly settings, package
APIs and flat module bindings when the file does not declare those sections.
When the file declares features, put central bindings in its `groups` block.
For plugins classified through flat module bindings, YAML can keep the
`features` selector, including `include_modules`. Declare `features` in the
file to use `between features` and `dependencies`. Inline `layers`, placement
paths, `third_party` and `cross_feature` cannot accompany `file`.

Each reference resolves relative to the YAML file that declares it,
including an `extends` base or uv member. A base can supply the architecture
file. Descendants can add other sections but cannot redeclare sections the
file owns or select a second file in the same scope. Use a local UTF-8 path ending
in `.smelt` with forward slashes. Parent traversal, external URLs and
links outside the declaring directory are rejected. The staged check
reads the index version of the referenced file.

## Extract an existing layout

```sh
smelt config extract-architecture
smelt config extract-architecture --write
smelt config show --sources
smelt check
```

First upgrade older configurations with [config migrate](upgrading.md).
By default extraction prints a preview. Use `--config path/to/smelt.yml`
to select a workspace member. With `--write` Smelt creates
`.smelt/architecture.smelt` and changes only the selected policy. An
existing destination is never overwritten.

The extractor factors repeated permissions into a layer pair when more than
half of the declared feature relations use it. It lists every difference as
an exact exception. Review these defaults before granting future dependencies.
The command reloads the proposed configuration in memory and compares the
effective policies, disregarding the order of cross-feature grants. It refuses
lossy conversions such as global feature allowances, custom feature paths
or third-party deny lists. Those projects can continue using inline YAML.

Keep the YAML and architecture file in the same commit. A full `smelt check`
finds violations introduced by a tighter policy alone. `--changed` compares
both revisions under the current policy.

The [VS Code extension](../editors/vscode/README.md) provides highlighting,
indentation, comments and snippets for architecture files. The
[YAML schema](schema/smelt.schema.json) covers both reference forms.
