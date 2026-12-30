# Project rules

A project rule gives a local convention its own name and repair
instruction. Use the built-in settings in [the configuration guide](configuration.md)
when they already express the convention.

You can also [load a rule pack](#load-a-rule-pack) from a library or
share a static JSON file across repositories.

## First rule

Add a file called `.smelt/rules/language.py`.

```python
from smelt.rules import comments, forbid

forbid(
    "project/comment-language",
    comments.containing_words("obviously", "simply", "just"),
    hint="Explain the constraint that makes the step necessary.",
)
```

List the file in the root `smelt.yml` and enable its rule.

```yaml
version: 5
project: {root_packages: [app]}
extensions: [.smelt/rules/*.py]
rules:
  project/comment-language: on
```

Run `smelt check --select project/comment-language`. The comment
`# Just retry the operation` produces one finding at the comment. The string
`"just"`, a docstring and the comment `# adjust the delay` pass. Words are
case-insensitive sequences of letters, digits and underscores.

Use `smelt rules --all` to see the loaded rules, `smelt explain project/comment-language`
to read the convention and `smelt context app/service.py --guide` to see
instructions for a file. A hint should tell the author how to fix the finding.

## Load a rule pack

Choose the sources in the root `smelt.yml`. Keep existing local rule files
in the same list. Each project decides which rules to enforce.

```yaml
version: 5
project: {root_packages: [app]}
extensions:
  - package:smelt-cli/fastapi
  - package:smelt-cli/fastapi-canon
  - package:smelt-cli/dishka
rules:
  fastapi/missing-route-contract: on
  fastapi-canon/contract-in-router: on
  dishka/redundant-provider: on
```

Run `smelt extensions sync` and commit `.smelt/extensions/*.json` with
`smelt.yml`. Inspect the result with `smelt rules --all` or
`smelt explain fastapi-canon`. A normal `smelt check` reads the local
snapshots. A staged check reads the Git index. Missing snapshots fail
configuration. Smelt never downloads or imports the library to load rules.

After a dependency update, sync again and review the diff. In CI,
`smelt extensions check` compares snapshots against installed packages
without writing. It exits with 1 for missing or stale snapshots and 2 for
invalid sources or missing distributions. Install those distributions in
the environment running Smelt for both extension commands. A standalone
hook only needs the snapshots to run `smelt check`.

The [FastAPI](../smelt/packs/fastapi.json),
[FastAPI Canon](../smelt/packs/fastapi-canon.json) and
[Dishka](../smelt/packs/dishka.json) compatibility packs ship with
`smelt-cli`. See the [migration guide](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#move-library-checks-to-project-rules)
to keep the previous policy. A pack can identify decorated handlers and
annotation wrappers for general structure checks. Loading the pack supplies
that context even when its individual checks are off.

## Ship rules with a library

Write the rules in `.smelt/pack.py` at the library root. For example, an
`example-sdk` distribution can require a short name for its only runner.

```python
from smelt.rules import RulePack, instances

sdk = RulePack("example-sdk")

sdk.require(
    "runner-name",
    instances.of("example_sdk.Runner").when_unique().named("runner"),
    hint="Rename the only Runner in this module to runner.",
)
```

Run these commands from the library root. No `smelt.yml` is needed.

```console
smelt extensions build
smelt extensions build --check
uv build
```

The first command writes `src/example_sdk/smelt/example-sdk.json` or
`example_sdk/smelt/example-sdk.json`. Smelt looks for one package directory
matching the namespace with hyphens replaced by underscores. For a different
layout, specify the paths explicitly.

```console
smelt extensions build definitions.py --output src/other/smelt/example-sdk.json
```

Include the generated file as package data in the wheel. The Python source can
stay in the library repository. If you commit the JSON, run the same command
with `--check` in CI. It leaves files untouched and returns 0 for current
output, 1 for missing or stale output and 2 for invalid input.

### Write a pack

Smelt parses the file without importing the library or running the declarations.
Use the [typed declarations](../smelt/rules/__init__.pyi) for editor completion.
Import names directly from `smelt.rules`, assign one `RulePack` and add
`.require(...)` or `.forbid(...)` calls to it. Use literal arguments. Helper
functions, aliases and computed values are unsupported.

Use lowercase names beginning with a letter, with digits and single hyphens
between words allowed. Built-in families, `project` and `all` are reserved
namespaces. Give each rule a short name. Smelt adds the namespace to produce
`example-sdk/runner-name`. The required `hint` supplies the instruction and
defaults for `summary` and `fix`. Set `imports=("example_sdk",)` to specify
top-level Python packages for discovery. By default Smelt infers them from
the selector or falls back to the namespace with underscores.

Use the same selector chains as [local rules](#names-calls-and-package-structure).
Smelt resolves `in_member` and `in_layer` when the consuming project loads
its policy. Use names declared by that project.
For more specialized checks, see the complete sources for
[FastAPI](../.smelt/packs/fastapi.py) (`decorator_keywords` and `instance_name`),
[FastAPI Canon](../.smelt/packs/fastapi_canon.py) (`separate_declarations` and
`redundant_response`) and [Dishka](../.smelt/packs/dishka.py) (`forwarding_factory`).

### Use the published pack

Install the wheel in the environment running Smelt. Add
`extensions: [package:example-sdk]` to the consuming project's `smelt.yml`
and run `smelt extensions sync`. Try `smelt check --select example-sdk/runner-name`
on a module with `from example_sdk import Runner as R` and `task_runner = R()`.
It should report the assignment. Enable `example-sdk/runner-name: on` in
`rules` to keep it.

Use `package:other-distribution/example-sdk` if the distribution and rule
namespace differ. A library publishing `fastapi_canon/smelt/fastapi-canon.json`
can supply `package:fastapi-canon` in place of `package:smelt-cli/fastapi-canon`.
Choose one source per namespace. To use a local JSON file, list an exact path
such as `.smelt/rules/example-sdk.json` directly and skip the sync step.

The distribution format is UTF-8 JSON. You can also write a
[format 1 manifest](../native/checker/project_rules/pack.rs) directly.
Smelt rejects unknown formats, fields, selectors and duplicate rule IDs.

## Names, calls and package structure

Add another file under the same directory. The following example assumes
`application` and `presentation` are declared architecture layers.

```python
from smelt.rules import calls, classes, forbid, packages, require

forbid(
    "project/generic-class-name",
    classes.name_ends_with("Manager", "Helper", "Utils"),
    hint="Name the class after the responsibility it owns.",
)

forbid(
    "project/direct-commit",
    calls.to("db.commit").in_layer("application"),
    hint="Let the unit of work commit the transaction.",
)

require(
    "project/command-handler",
    classes.name_ends_with("Handler").in_layer("application").method("handle").is_async(),
    hint="Implement async def handle on each application handler.",
)

require(
    "project/presentation-structure",
    packages.in_layer("presentation").files("router.py", "mapper.py", "schemas.py"),
    hint="Keep the router, mapper and schemas in separate presentation modules.",
)
```

Add the corresponding entries to the existing `rules` mapping.

```yaml
rules:
  project/comment-language: on
  project/generic-class-name: on
  project/direct-commit: on
  project/command-handler: on
  project/presentation-structure: on
```

- `classes.named("Manager", "Helper")` checks exact names. Both class selectors
  are case-sensitive and inspect class definitions. A required async method
  must be declared directly in the class body. Inherited methods do not count.
- `calls.to("db.commit")` matches `import db; db.commit()` and
  `from db import commit as save; save()`. Both forms work inside a function.
  Smelt resolves the name in the scope of the call. A parameter or local
  assignment can hide an outer import inside that function without affecting
  its siblings. Smelt skips a name bound twice in one scope, an import
  affected by a `global` or `nonlocal` declaration, and a binding used to
  write an attribute or item. It skips relative imports and wildcard imports
  and does not infer a receiver's type.
- `packages.in_layer(...).files(...)` checks each source package with an
  `__init__.py` in the layer, including nested packages. Each required file
  must be a direct source module in Smelt's inventory. One finding on the
  initializer lists the missing files. A subpackage called `mapper` cannot
  satisfy a required `mapper.py`. Namespace packages have no initializer and
  are skipped.

## Limit a rule to part of a project

The same layer name can appear in several workspace members. For example,
to check only the agent's core, add this declaration to a listed file.

```python
from smelt.rules import classes, forbid

forbid(
    "project/agent-helper",
    classes.named("Helper")
    .in_member("runtimes/agent")
    .in_layer("core")
    .in_package("agent_runtime.core")
    .excluding_package("agent_runtime.core.legacy"),
    hint="Name the agent capability this class provides.",
)
```

Each condition must hold, even with `--select`. The same limits apply to
`smelt context` for existing and planned modules. Without a scope, selectors
check all production sources. Test files are outside project rules.

- `in_member` takes the exact root-relative path of a discovered uv workspace
  member. Use forward slashes. The member need not have its own config.
- `in_package` includes the named module or package and its descendants.
  `agent_runtime.core` includes `agent_runtime.core.tools` and leaves
  `agent_runtime.core_api` alone.
- `excluding_package` removes one or more dotted subtrees by the same rule.
- `in_layer` uses the architecture layer assigned to the source.

Apply these methods directly after the selector, before `.method(...)` or
`.only_in_modules(...)`.
For a package requirement, start with `packages.in_member(...)`,
`packages.in_package(...)` or `packages.in_layer(...)`, then add any other
conditions before `.files(...)`. Use each positive condition at most once.

## Name a unique instance

Use a Python declaration for a naming convention specific to one repository.
Put optional scope conditions before `when_unique()`.

```python
from smelt.rules import instances, require

require(
    "project/jobs-name",
    instances.of("fastapi_canon.Background")
    .in_package("app.features")
    .when_unique()
    .named("jobs"),
    hint="Name the only background registry jobs.",
)
```

Smelt resolves imports and aliases for module-level constructor calls.
It skips ambiguous assignments, multiple instances and an occupied target
name. The declaration works independently of the library packs.

## Restrict where a call is allowed

Use `require` with `calls.to(...).only_in_modules(...)` to allow a factory
call in specific modules. For example, each feature can declare background
jobs in its own `presentation/jobs.py` or `presentation/jobs/` package.

```python
from smelt.rules import calls, require

require(
    "project/canon-job-placement",
    calls.to("fastapi_canon.Background")
    .in_package("app.features")
    .only_in_modules("app.features.*.presentation.jobs.**"),
    hint="Declare background jobs in presentation/jobs.py or presentation/jobs/.",
)
```

Enable `project/canon-job-placement` in `rules` or try it with
`smelt check --select project/canon-job-placement`.
The rule allows `Background()` in `app.features.alerts.presentation.jobs` and
`app.features.browser.presentation.jobs.replay`. A call in
`app.features.alerts.presentation.router` reports the caller and the allowed
pattern. An import or type annotation alone passes. A feature without a call
needs no jobs module.

Pass one or more full dotted module patterns. A match with any one permits
the call. Each wildcard occupies a complete segment. `*` matches one segment
and a trailing `.**` includes the named module and all its descendants.
For example, `.only_in_modules("app.root", "app.*.presentation.router")`
allows `app.root` and `app.orders.presentation.router` but excludes
`app.root.other`. The usual scope and `calls.to` alias resolution apply.

## Check direct imports

Use [package contracts](architecture.md#restrict-entry-points-by-consumer)
when a package owns its interface. Use an import selector to combine caller
and target conditions under a local rule name.

```python
from smelt.rules import forbid, imports, require

forbid(
    "project/domain-imports-orm",
    imports.from_layer("domain").to_package("sqlalchemy")
    .excluding_package("app.domain.legacy"),
    hint="Use the domain type and map it in the adapter.",
)

require(
    "project/feature-contracts",
    imports.from_layer("application").cross_feature().through("contracts"),
    hint="Import from the other feature's contracts module.",
)

require(
    "project/accounts-entry",
    imports.from_package("app.features.reminders")
    .to_package("app.features.accounts").through("."),
    hint="Import recipients from app.features.accounts.",
)
```

List the declaration file in `extensions` and enable each rule in `rules`
or try it with `smelt check --select project/accounts-entry`.

- `from_package` and `from_layer` select the caller. They mean the same
  as `in_package` and `in_layer`. The usual member and exclusion scopes apply.
- `to_package` selects a dotted name and its descendants. `to_layer`
  selects the resolved module's layer. `cross_feature()` requires two
  distinct feature packages. Combine conditions to require all of them.
- Use `forbid` to report matching imports. For `require`, finish with
  `through` and one or more exact entry points. Names are relative to
  `to_package` or, with only `cross_feature()`, the target feature.
  A dot means that package itself. A caller with no such imports passes.

The checker sees direct production imports, including aliases, relative
imports, submodules imported through their parent and recognized literal
loaders. A re-exported symbol keeps its facade as the target. For external
packages Smelt knows the module in a `from` clause and cannot tell whether
an imported attribute is a submodule. Type-only imports follow
`architecture.import_graph.type_checking`. Transitive paths are outside
these rules. No project rule grants access through another boundary.

## Keep domain vocabulary in its owning package

A shared runtime can pick up business terms in a field, route or prompt
without importing the domain. Choose the words and repair hints locally.
For example, a workspace with a member at `runtimes/agent` can declare
the following rules in `.smelt/rules/domain.py`.

```python
from smelt.rules import forbid, identifiers, modules, strings

forbid(
    "project/runtime-domain-names",
    identifiers.containing_words("portfolio", "held_symbols", "etf")
    .in_member("runtimes/agent"),
    hint="Move the business model into the owning domain package.",
)
forbid(
    "project/runtime-domain-text",
    strings.containing_words("watchlist", "etfs").in_package("agent_runtime"),
    hint="Supply instructions and routes from the domain package.",
)
forbid(
    "project/shared-domain-modules",
    modules.containing_words("portfolio", "watchlist").in_package("shared_sdk"),
    hint="Move the module into the owning domain package.",
)
```

List the file in `extensions` and try each rule with `smelt check --select`
before enabling it. Check ambiguous words against the project's own code.

| Selector | What Smelt checks | Example match |
| --- | --- | --- |
| `identifiers` | Python identifier tokens, including definitions, parameters, fields, aliases, attributes and uses | `hasPortfolioAccess`, `heldSymbols`, `ETFQuery` |
| `strings` | Each string literal and each static part of an interpolated string | `"/research/etfs/{symbol}"`, `f"Review the watchlist for {user}"` |
| `modules` | Each segment of a source file's dotted module name, including parent packages | `shared_sdk.portfolio_tools.reports` |

These three selectors split on punctuation, spaces, underscores, lower-to-upper
case transitions and the boundary between an acronym and a capitalized word.
Comparison uses lowercase whole words. `stock` leaves `stockholm` alone.
Spell out plurals separately. Terms can contain letters, digits, underscores,
spaces and hyphens. A compound such as `held_symbols` requires adjacent words
in the same name, segment or literal. It skips `held_new_symbols` and
`f"held {name} symbols"`. The comment selector keeps its own word boundaries.

Smelt skips bytes, comments and module, class and function docstrings.
It checks each quoted part of adjacent literals separately and never
evaluates substitutions. A string literal inside a substitution is a separate
literal. The first matching term per selector and source item supplies the
finding. For decoded escapes the location can point to the start of the
literal. Module findings point to the start of each affected source file.
Reports give the configured term, location and repair without printing the
source line of a vocabulary finding.

The [scope checks](#catch-stale-scopes) still pass when the last forbidden
word disappears. If `agent_runtime` is renamed, the next full check flags
the outdated `in_package("agent_runtime")` declaration even if no string
contains `watchlist` or `etfs`.

If the runtime moves to another member and only empty `__init__.py` files
remain in `runtimes/agent`, the member rule reports an empty scope. Code
under `excluding_package("agent_runtime.adapters")` cannot satisfy that
rule. Update the member path when you move the implementation.

## Loading and compatibility

The Python declaration syntax is experimental and may change between releases. Editor
completion and type checking use the installed `smelt.rules` stub. Smelt reads
the declarations as data. It never imports or executes the file. Do not run
the declarations with Python.

- For local Python rules, list exact files or a final `*.py` under `.smelt/`, relative to the project
  root. A glob matches one directory. Unlisted files are ignored. An empty
  match, duplicate rule ID or unsupported statement fails configuration.
- In local rule files, import directly from `smelt.rules`. Use top-level `forbid` and
  `require` calls with string literals. Assignments, helper functions, aliases
  and callbacks are unsupported. Start each ID with `project/` and use a
  lowercase, hyphenated finding name.
- Loading a declaration makes it available for selection. Activate it in
  `rules` or select it explicitly. Every finding fails the check. The usual
  rule overrides, ignores and suppressions apply.
- Staged checks read the rule files from the Git index. As with other policy
  changes, a comparison applies the current rules to both revisions. Run
  a full check to see pre-existing violations of a new rule.

## Catch stale scopes

Run a full `smelt check` in CI after moving or renaming packages. Listing
rule files in `extensions` activates four checks on enabled project rules.
They point to the declaration in the rule file. A rule can cover a file
without finding a single violation.

- [Unknown package](rules/meta/unknown-project-rule-package.md) reports
  an `in_package` name missing from Smelt's production inventory. Check the
  package spelling and `project.exclude`. Smelt skips follow-up findings
  about that missing subtree.
- [Unused exclusion](rules/meta/unused-project-rule-exclusion.md) reports
  each `excluding_package` argument that removes no eligible file. This
  includes old names, exclusions outside the selected member or layer and
  subtrees already covered by a broader exclusion.
- [Empty scope](rules/meta/empty-project-rule-scope.md) reports a rule
  that reaches no file after combining its scopes, exclusions and local
  rule settings. For code checks with `in_member`, files containing only a
  docstring, `pass` or `...` and empty package markers cannot keep the
  scope alive. A comment rule can still check comments in those files.
  A package layout requirement checks the directory of each initializer,
  even an empty one.
- [Empty target](rules/meta/empty-project-rule-target.md) reports a class
  requirement when no class in scope matches any of its names or suffixes.
  For example, after renaming `AgentHandler` to `AgentWorker`, update
  `classes.named("AgentHandler")` in the requirement. A matching class
  with a missing method gets the usual method finding instead. Forbidden
  classes, calls and words can be absent.

An unknown `in_member` path or layer fails when Smelt loads the declaration.
After moving code between members, check both the path and the package.
Smelt cannot infer the intended destination if unrelated code remains
in the old member. Combine `in_member` and `in_package` to constrain both.

For example, after moving `app.core.adapters` to `app.adapters`, a rule
on `app.core` can drop `.excluding_package("app.core.adapters")`. The new
location is already outside the rule's scope.

Changed, staged and path-limited checks skip this audit. Selecting a
project rule alone runs that rule. To inspect one scope check across
the enabled declarations, use its own name, for example
`smelt check --select meta/empty-project-rule-scope`.

## Extending the checker

The internal contract lives in
[`plan.rs`](../native/checker/project_rules/plan.rs). The
[Python frontend](../native/checker/project_rules/python.rs) lowers declarations
into typed queries. A syntax change can produce the same plan. The
[source adapter](../native/checker/project_rules/source.rs) supplies facts from
the existing parse, import bindings, layers and file inventory. The
[matcher](../native/checker/project_rules/engine.rs) evaluates those facts
without access to Python syntax or the filesystem.

For a new spelling, update the frontend and type stub and test the resulting
plan. For a new condition on existing facts, extend the query and matcher.
Only a new kind of fact needs work in the source adapter. The plan is internal
and no serialized format is required in a project.
