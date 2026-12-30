# Project rules

Give a convention that only this project has its own name and repair hint. To reuse the
rules of a library, see [rule packs](rule-packs.md).

## First rule

```python
# .smelt/rules/language.py
from smelt.rules import comments, forbid

forbid(
    "project/comment-language",
    comments.containing_words("obviously", "simply", "just"),
    hint="Explain the constraint that makes the step necessary.",
)
```

```yaml
# smelt.yml
extensions: [.smelt/rules/*.py]
rules:
  project/comment-language: on
```

Smelt reads this file but never runs it, so write only literal arguments. The syntax is
experimental and may change between releases. The following examples omit the import.

## Names, calls and package structure

```python
forbid(
    "project/generic-class-name",
    classes.name_ends_with("Manager", "Helper"),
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
    packages.in_layer("presentation").files("router.py", "schemas.py"),
    hint="Keep the router and schemas in separate presentation modules.",
)
```

`calls.to` follows imports and aliases. It does not infer the type of a receiver, so it
misses `session.commit()` on a parameter.

## Restrict where a call is allowed

```python
require(
    "project/job-placement",
    calls.to("queue_lib.Background").only_in_modules("app.features.*.presentation.jobs.**"),
    hint="Declare background jobs in presentation/jobs.py.",
)
```

`*` matches one name. A final `.**` matches the module and everything below it.

## Name a unique instance

```python
require(
    "project/jobs-name",
    instances.of("queue_lib.Background").when_unique().named("jobs"),
    hint="Name the only background registry jobs.",
)
```

Checks modules that create exactly one instance at the top level.

## Check direct imports

```python
forbid(
    "project/domain-imports-orm",
    imports.from_layer("domain").to_package("sqlalchemy"),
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
    .to_package("app.features.accounts")
    .through("."),
    hint="Import from app.features.accounts.",
)
```

`through` names the permitted modules inside the target; `"."` is the target package
itself.

## Keep domain vocabulary in its owning package

```python
forbid(
    "project/runtime-names",
    identifiers.containing_words("portfolio", "held_symbols").in_package("agent_runtime"),
    hint="Move the business model into the owning domain package.",
)
forbid(
    "project/runtime-text",
    strings.containing_words("watchlist").in_package("agent_runtime"),
    hint="Supply instructions from the domain package.",
)
forbid(
    "project/shared-modules",
    modules.containing_words("portfolio").in_package("shared_sdk"),
    hint="Move the module into the owning domain package.",
)
```

Matches whole words, also inside `hasPortfolioAccess`. List plurals separately.

## Limit a rule to part of a project

```python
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

All conditions must hold. Project rules never check test files.

## Catch stale scopes

```text
.smelt/rules/structure.py:33:1 meta/unused-project-rule-exclusion project/domain-imports-orm excludes 'app.domain.old' but this removes no additional source
.smelt/rules/structure.py:43:1 meta/unknown-project-rule-package project/domain-names names unknown production package or module 'app.applicaton'
```

A full `smelt check` reports enabled rules whose scope no longer matches any code.
