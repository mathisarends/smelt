# Rule catalog redesign

**Accepted design, available for migration review.** Smelt will expose 114 rules in
11 families. The [mapping](#catalog-map) covers all 122 diagnostics in
[the original catalog](https://github.com/mathisarends/smelt/blob/82801fd04ad4ef830324409d8bc8bdbfae667dd5/smelt/rules/catalog.json).
This decision covers the rule boundaries, family assignments and names.
The [selection guide](../rule-selection.md) describes the CLI that ships today.

The [configuration decision](config-v3.md) defines how these rules are
selected. The [identifier decision](#identifiers-at-cutover) retires the old
codes as public selectors. They identify the inputs to the migration map.

## What counts as one rule?

A rule expresses one choice a team can make about its code. Start with a
sentence that explains the expectation and a nearby example that should pass.
Different syntax can provide evidence for the same decision. Keep two rules
when a team has a concrete reason to enforce one more strictly, or when one
finding is much less certain. A shared section in the docs can explain their
relationship without introducing another setting.

Of the original names, 87 stay unchanged and 22 move or change individually.
The remaining 13 checks form five rules. Each check keeps its own applicability
conditions. Combining two checks never supplies a missing prerequisite.

### Five shared decisions

| Rule | Decision and boundary |
| --- | --- |
| `visibility/prefer-private-symbol` | Review functions, methods, constants, type aliases and attributes with no observed production use beyond their visibility boundary. Test-only use is useful evidence. Respect exports, public signatures and uncertain bindings. Consumers outside the analyzed code may still need a public API. |
| `architecture/forbidden-layer-dependency` | Check whether a layer may reach a dependency. Internal targets use the layer allowlist. External packages use the third-party policy. An internal allowlist alone imposes no third-party restriction. |
| `layout/module-name-convention` | Check module and package names against the configured names and private-module convention. Either condition can apply on its own. Private function names are outside this rule. |
| `typing/implicit-keyword-contract` | Make keyword arguments discoverable at the definition and the call site. Look for an unconstrained keyword parameter or a single-use dictionary hiding fixed arguments. Preserve typed `Unpack`, simple forwarding and reused mappings. |
| `frameworks/fastapi-canon-contract-in-router` | Keep wire model and HTTP error definitions out of FastAPI Canon router modules. Importing those definitions into the router remains valid. |

The keyword rule concerns calls. A conditional expansion that builds a
dictionary stays in `idioms/conditional-dict-unpacking`. Requiring validated
inputs belongs to `frameworks/prefer-pydantic-model`. A `TypedDict` can be
the right contract for `Unpack`.

### Decisions that stay separate

| Existing checks | Example that distinguishes them |
| --- | --- |
| ARC002 and ARC005 | A feature may reach another through an allowed pair while shared code must remain independent of all features. |
| ARC007 and ARC016 | A module can be public while only a subset of its names is available to a particular consumer. |
| ARC008 and IMP001 | Ten callers might each import the same symbol from a single module. This suggests a missing export even though no caller uses several import paths. |
| VIS011 and VIS012 | A plugin API can deliberately expose a sibling package's type and still forbid bypassing an intermediate package. |
| CPX002 and CPX008 | A team may want a local name for an awaited argument and still allow `Parser().parse(text)`. |
| LAY005 and LAY008 | A static helper can belong with a class even when private constants belong at module scope. |
| MOD005 and MOD011 | Writing a field after construction is observable. A mutable collection in a frozen dataclass only shows that mutation is possible. |
| TYP007 and TYP009 | A positional tuple can be a stable lookup key while a return dictionary with fixed fields deserves a named type. |
| TYP001 and TYP002 | A prohibited future import violates an explicit policy. A seemingly redundant one may serve a runtime consumer. TYP006 separately covers quoting annotations. |
| TYP005 and TYP010 | Repeated literal sets may name distinct concepts. Replacing a literal set with an existing enum also changes the caller's type contract. |
| TST006 and TST007 | A smoke test may deliberately have no assertion. A test whose assertions all disappear for an empty result may pass by accident. |
| TST009 and TST017 | A loop over independent examples may need parametrization. A branch in an already parametrized test may need a separate scenario. |

## Families and names

Use `family/finding` and kebab-case. Choose the family by the decision a
reader needs to make. For example, an import can cross a layer boundary
(`architecture`), bypass a supported entry point (`api`), contribute to a
module's dependency count (`complexity`), or use the wrong spelling (`layout`).
The four former `imports` rules move to `api`, `complexity` and `layout`.

Use `forbidden-` for a prohibited case, `missing-` for a required element,
`misplaced-` for the wrong location and `excess-` for a limit. Reserve
`redundant-` for something removable and `prefer-` for a concrete alternative.
A public symbol with only local use may still be necessary, which is why the
rule is called `prefer-private-symbol`. Use `-convention` for a choice of
forms. A direct description such as `import-cycle` works on its own.

## Identifiers at cutover

**Decision for the breaking release.** Use the full rule name as the
only public identifier for an individual rule in configuration, `--select`,
`explain` and suppressions. Family selectors still describe sets of rules
in configuration and CLI selection. Inline exceptions require a full name
and a reason. Move file-wide exceptions to scoped YAML entries.
Codes are short, but their prefixes can become misleading. For example,
`VIS012` moves to `api/foreign-reexport`. The name tells a reviewer both
where to look and what the exception allows.

For example, consider an externally loaded function that appears to have only
test callers. The following example uses the proposed name.

```python
def load_plugin():  # smelt: ignore[visibility/prefer-private-symbol] -- Loaded by the external plugin host.
    return Plugin()
```

The exception would cover this rule at the existing statement scope. That is
a real change from `ignore[VIS009]`. If tests stop calling the function and
another visibility check now applies, the same suppression could still match.
Review the reason before changing it. A reason that only covers test access
may no longer apply.

- Reject retired codes, prefixes, names and the old `imports` family with
  actionable migration errors. Never silently broaden a narrow exception,
  enable another check or drop a conflicting severity. Review family
  selectors whose membership changes, including those whose spelling survives.
- Use the public name for the rule in reports. Keep a finding ID for one
  occurrence. Diagnostic details can explain the observed evidence without
  creating a second set of selectors.
- Version the baseline format if identity changes. Require an explicit
  migration or review of incompatible entries. Rebuilding a baseline from all
  current findings could accept new debt. The existing
  [fingerprints](../../smelt/diagnostics/debt.py) use codes, including a
  [historical mapping](../../smelt/diagnostics/legacy_codes.py).

The current [registry tests](../../tests/rules/test_registry.py) tie code
prefixes to families. [Inline suppressions](../../native/checker/suppressions.rs)
resolve names to codes. Both assumptions need revisiting at cutover.
Use [the read-only migration review](../configuration.md#reviewing-the-v3-rule-catalog)
to compare a project's effective v2 selections against this map. The checker
still applies v2 selectors and exceptions.

## Catalog map

Read each row from left to right. Repeated target names represent the five
shared decisions above. The first two columns identify the historical checks.
The last column is the agreed public vocabulary.

- [architecture](#architecture) (12)
- [api](#api) (11)
- [visibility](#visibility) (3)
- [layout](#layout) (13)
- [complexity](#complexity) (12)
- [modeling](#modeling) (15)
- [typing](#typing) (8)
- [idioms](#idioms) (10)
- [frameworks](#frameworks) (5)
- [tests](#tests) (18)
- [meta](#meta) (7)

### architecture

Which modules can depend on each other, and which source files does the architecture cover?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [ARC001](../rules/architecture/forbidden-layer-dependency.md) | `architecture/layer-boundary` | `architecture/forbidden-layer-dependency` |
| [ARC003](../rules/architecture/forbidden-layer-dependency.md) | `architecture/forbidden-third-party-import` | `architecture/forbidden-layer-dependency` |
| [ARC002](../rules/architecture/cross-feature-import.md) | `architecture/cross-feature-import` | `architecture/cross-feature-import` |
| [ARC005](../rules/architecture/shared-imports-feature.md) | `architecture/shared-imports-feature` | `architecture/shared-imports-feature` |
| [ARC006](../rules/architecture/composition-root-leak.md) | `architecture/composition-root-leak` | `architecture/composition-root-leak` |
| [ARC015](../rules/architecture/forbidden-importer.md) | `architecture/forbidden-importer` | `architecture/forbidden-importer` |
| [ARC017](../rules/architecture/eager-optional-import.md) | `architecture/eager-optional-import` | `architecture/eager-optional-import` |
| [ARC009](../rules/architecture/member-boundary.md) | `architecture/member-boundary` | `architecture/member-boundary` |
| [ARC010](../rules/architecture/undeclared-member-dependency.md) | `architecture/undeclared-member-dependency` | `architecture/undeclared-member-dependency` |
| [ARC004](../rules/architecture/import-cycle.md) | `architecture/import-cycle` | `architecture/import-cycle` |
| [ARC011](../rules/architecture/unknown-layer.md) | `architecture/unknown-layer` | `architecture/unknown-layer` |
| [ARC012](../rules/architecture/unclassified-module.md) | `architecture/unclassified-module` | `architecture/unclassified-module` |
| [ARC013](../rules/architecture/uncovered-source.md) | `architecture/uncovered-source` | `architecture/uncovered-source` |

### api

Which entry points and names does a package expose, and how should callers use them?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [ARC014](../rules/api/missing-required-module.md) | `architecture/missing-required-module` | `api/missing-required-module` |
| [ARC007](../rules/api/forbidden-module-import.md) | `architecture/non-public-module-import` | `api/forbidden-module-import` |
| [ARC016](../rules/api/forbidden-symbol-import.md) | `architecture/forbidden-symbol-import` | `api/forbidden-symbol-import` |
| [ARC008](../rules/api/missing-facade-export.md) | `architecture/missing-facade-export` | `api/missing-facade-export` |
| [IMP001](../rules/api/excess-package-import-paths.md) | `imports/excess-package-imports` | `api/excess-package-import-paths` |
| [IMP004](../rules/api/prefer-facade-import.md) | `imports/prefer-package-import` | `api/prefer-facade-import` |
| [VIS011](../rules/api/deep-reexport.md) | `visibility/deep-package-reexport` | `api/deep-reexport` |
| [VIS012](../rules/api/foreign-reexport.md) | `visibility/foreign-package-reexport` | `api/foreign-reexport` |
| [VIS008](../rules/api/reexport-convention.md) | `visibility/reexport-convention` | `api/reexport-convention` |
| [VIS003](../rules/api/misplaced-dunder-all.md) | `visibility/misplaced-dunder-all` | `api/misplaced-dunder-all` |
| [LAY010](../rules/api/reexport-only-module.md) | `layout/reexport-only-module` | `api/reexport-only-module` |

### visibility

Which symbols should be public, and who may use private implementation details?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [VIS001](../rules/visibility/prefer-private-symbol.md) | `visibility/internal-public-member` | `visibility/prefer-private-symbol` |
| [VIS002](../rules/visibility/prefer-private-symbol.md) | `visibility/internal-public-module-symbol` | `visibility/prefer-private-symbol` |
| [VIS004](../rules/visibility/prefer-private-symbol.md) | `visibility/internal-public-attribute` | `visibility/prefer-private-symbol` |
| [VIS009](../rules/visibility/prefer-private-symbol.md) | `visibility/test-only-public-function` | `visibility/prefer-private-symbol` |
| [VIS010](../rules/visibility/prefer-private-symbol.md) | `visibility/test-only-public-attribute` | `visibility/prefer-private-symbol` |
| [VIS005](../rules/visibility/foreign-private-access.md) | `visibility/foreign-private-access` | `visibility/foreign-private-access` |
| [VIS006](../rules/visibility/redundant-private-delegate.md) | `visibility/redundant-private-delegate` | `visibility/redundant-private-delegate` |

### layout

How are files named and declarations, imports and documentation organized?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [LAY001](../rules/layout/module-name-convention.md) | `layout/forbidden-module-name` | `layout/module-name-convention` |
| [LAY003](../rules/layout/module-name-convention.md) | `layout/forbidden-private-module` | `layout/module-name-convention` |
| [LAY009](../rules/layout/redundant-module-name.md) | `layout/redundant-module-name` | `layout/redundant-module-name` |
| [LAY007](../rules/layout/file-name-convention.md) | `layout/file-name-convention` | `layout/file-name-convention` |
| [LAY013](../rules/layout/workspace-layout-convention.md) | `layout/workspace-layout-convention` | `layout/workspace-layout-convention` |
| [IMP003](../rules/layout/import-style-convention.md) | `imports/forbidden-import-style` | `layout/import-style-convention` |
| [LAY004](../rules/layout/definition-order.md) | `layout/definition-order` | `layout/definition-order` |
| [LAY006](../rules/layout/callee-before-caller.md) | `layout/callee-before-caller` | `layout/callee-before-caller` |
| [LAY011](../rules/layout/misplaced-module-logger.md) | `layout/misplaced-module-logger` | `layout/misplaced-module-logger` |
| [LAY005](../rules/layout/misplaced-static-helper.md) | `layout/misplaced-static-helper` | `layout/misplaced-static-helper` |
| [LAY008](../rules/layout/misplaced-private-constant.md) | `layout/misplaced-private-constant` | `layout/misplaced-private-constant` |
| [LAY002](../rules/layout/module-docstring-convention.md) | `layout/module-docstring-convention` | `layout/module-docstring-convention` |
| [IDM005](../rules/layout/missing-interface-docstring.md) | `idioms/missing-interface-docstring` | `layout/missing-interface-docstring` |
| [LAY012](../rules/layout/redundant-comment.md) | `layout/redundant-comment` | `layout/redundant-comment` |

### complexity

Where does one expression, function or module take on too much work or repeat existing logic?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [CPX001](../rules/complexity/excess-attribute-depth.md) | `complexity/excess-attribute-depth` | `complexity/excess-attribute-depth` |
| [CPX002](../rules/complexity/inline-call-argument.md) | `complexity/inline-call-argument` | `complexity/inline-call-argument` |
| [CPX008](../rules/complexity/inline-constructor-receiver.md) | `complexity/inline-constructor-receiver` | `complexity/inline-constructor-receiver` |
| [CPX005](../rules/complexity/forbidden-nested-conditional.md) | `complexity/forbidden-nested-conditional` | `complexity/forbidden-nested-conditional` |
| [CPX006](../rules/complexity/excess-comprehension-steps.md) | `complexity/excess-comprehension-loops` | `complexity/excess-comprehension-steps` |
| [CPX003](../rules/complexity/excess-positional-parameters.md) | `complexity/excess-positional-parameters` | `complexity/excess-positional-parameters` |
| [CPX010](../rules/complexity/excess-constructor-parameters.md) | `complexity/excess-constructor-parameters` | `complexity/excess-constructor-parameters` |
| [CPX007](../rules/complexity/excess-constructor-decisions.md) | `complexity/excess-constructor-decisions` | `complexity/excess-constructor-decisions` |
| [IMP002](../rules/complexity/excess-module-imports.md) | `imports/excess-module-imports` | `complexity/excess-module-imports` |
| [VIS007](../rules/complexity/excess-private-definitions.md) | `visibility/excess-private-definitions` | `complexity/excess-private-definitions` |
| [CPX004](../rules/complexity/duplicate-function.md) | `complexity/duplicate-function` | `complexity/duplicate-function` |
| [CPX009](../rules/complexity/duplicate-parameter-group.md) | `complexity/duplicate-parameter-group` | `complexity/duplicate-parameter-group` |

### modeling

How are domain values, classes and errors represented?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [MOD002](../rules/modeling/forbidden-class-affix.md) | `modeling/forbidden-class-affix` | `modeling/forbidden-class-affix` |
| [MOD009](../rules/modeling/duplicate-class-name.md) | `modeling/duplicate-class-name` | `modeling/duplicate-class-name` |
| [MOD007](../rules/modeling/prefer-project-base-class.md) | `modeling/prefer-project-base-class` | `modeling/prefer-project-base-class` |
| [MOD013](../rules/modeling/prefer-error-name.md) | `modeling/prefer-error-name` | `modeling/prefer-error-name` |
| [MOD008](../rules/modeling/prefer-domain-exception.md) | `modeling/prefer-domain-exception` | `modeling/prefer-domain-exception` |
| [MOD004](../rules/modeling/str-enum-value-convention.md) | `modeling/str-enum-value-convention` | `modeling/str-enum-value-convention` |
| [MOD001](../rules/modeling/redundant-str-enum-value.md) | `modeling/redundant-str-enum-value` | `modeling/redundant-str-enum-value` |
| [MOD003](../rules/modeling/prefer-str-enum-discriminator.md) | `modeling/prefer-str-enum-discriminator` | `modeling/prefer-str-enum-discriminator` |
| [MOD006](../rules/modeling/missing-dataclass-option.md) | `modeling/missing-dataclass-option` | `modeling/missing-dataclass-option` |
| [MOD005](../rules/modeling/dataclass-field-mutation.md) | `modeling/dataclass-field-mutation` | `modeling/dataclass-field-mutation` |
| [MOD011](../rules/modeling/mutable-field-in-frozen-dataclass.md) | `modeling/mutable-field-in-frozen-dataclass` | `modeling/mutable-field-in-frozen-dataclass` |
| [MOD010](../rules/modeling/implicit-duration-unit.md) | `modeling/implicit-duration-unit` | `modeling/implicit-duration-unit` |
| [MOD012](../rules/modeling/parallel-record-fields.md) | `modeling/parallel-record-fields` | `modeling/parallel-record-fields` |
| [TYP007](../rules/modeling/anonymous-tuple-record.md) | `typing/anonymous-tuple-type` | `modeling/anonymous-tuple-record` |
| [TYP009](../rules/modeling/anonymous-dict-return.md) | `typing/anonymous-dict-type` | `modeling/anonymous-dict-return` |

### typing

How do annotations and signatures express a contract?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [TYP001](../rules/typing/forbidden-future-annotations.md) | `typing/forbidden-future-annotations` | `typing/forbidden-future-annotations` |
| [TYP002](../rules/typing/redundant-future-annotations.md) | `typing/redundant-future-annotations` | `typing/redundant-future-annotations` |
| [TYP006](../rules/typing/prefer-unquoted-annotations.md) | `typing/prefer-deferred-annotations` | `typing/prefer-unquoted-annotations` |
| [TYP005](../rules/typing/duplicate-literal-type.md) | `typing/duplicate-literal-type` | `typing/duplicate-literal-type` |
| [TYP010](../rules/typing/literal-duplicates-enum.md) | `typing/duplicate-enum-literal` | `typing/literal-duplicates-enum` |
| [TYP011](../rules/typing/implicit-keyword-contract.md) | `typing/unstructured-kwargs` | `typing/implicit-keyword-contract` |
| [IDM011](../rules/typing/implicit-keyword-contract.md) | `idioms/implicit-keyword-arguments` | `typing/implicit-keyword-contract` |
| [TYP008](../rules/typing/prefer-inline-type-parameters.md) | `typing/prefer-inline-type-parameters` | `typing/prefer-inline-type-parameters` |
| [TYP004](../rules/typing/deprecated-async-contextmanager-return.md) | `typing/deprecated-async-contextmanager-return` | `typing/deprecated-async-contextmanager-return` |

### idioms

Which local Python expression or statement makes the behavior clearer?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [IDM001](../rules/idioms/bundled-instance-assignment.md) | `idioms/bundled-instance-assignment` | `idioms/bundled-instance-assignment` |
| [IDM010](../rules/idioms/conditional-dict-unpacking.md) | `idioms/conditional-dict-unpacking` | `idioms/conditional-dict-unpacking` |
| [TYP003](../rules/idioms/fallback-on-falsy-value.md) | `typing/implicit-optional-default` | `idioms/fallback-on-falsy-value` |
| [IDM008](../rules/idioms/loop-invariant-collection.md) | `idioms/loop-invariant-collection` | `idioms/loop-invariant-collection` |
| [IDM002](../rules/idioms/prefer-match-type-dispatch.md) | `idioms/prefer-match-type-dispatch` | `idioms/prefer-match-type-dispatch` |
| [IDM003](../rules/idioms/prefer-callable-instance.md) | `idioms/prefer-callable-instance` | `idioms/prefer-callable-instance` |
| [IDM006](../rules/idioms/missing-broad-except-reason.md) | `idioms/missing-broad-except-reason` | `idioms/missing-broad-except-reason` |
| [IDM004](../rules/idioms/redundant-name-alias.md) | `idioms/redundant-name-alias` | `idioms/redundant-name-alias` |
| [IDM007](../rules/idioms/duplicate-narrowing-assert.md) | `idioms/duplicate-narrowing-assert` | `idioms/duplicate-narrowing-assert` |
| [IDM009](../rules/idioms/redundant-getattr.md) | `idioms/redundant-getattr` | `idioms/redundant-getattr` |

### frameworks

Which conventions depend on a particular library?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [FWK001](../rules/frameworks/prefer-secret-type.md) | `frameworks/prefer-secret-type` | `frameworks/prefer-secret-type` |
| [FWK005](../rules/frameworks/forbidden-settings-default.md) | `frameworks/forbidden-settings-default` | `frameworks/forbidden-settings-default` |
| [FWK006](../rules/frameworks/prefer-pydantic-model.md) | `frameworks/prefer-pydantic-model` | `frameworks/prefer-pydantic-model` |
| [FWK002](../rules/frameworks/redundant-dishka-provider.md) | `frameworks/redundant-dishka-provider` | `frameworks/redundant-dishka-provider` |
| [FWK003](../rules/frameworks/fastapi-canon-contract-in-router.md) | `frameworks/fastapi-canon-wire-model-in-router` | `frameworks/fastapi-canon-contract-in-router` |
| [FWK004](../rules/frameworks/fastapi-canon-contract-in-router.md) | `frameworks/fastapi-canon-error-in-router` | `frameworks/fastapi-canon-contract-in-router` |

### tests

What behavior do tests check, and how independent and repeatable are their scenarios?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [TST001](../rules/tests/misplaced-test.md) | `tests/misplaced-test` | `tests/misplaced-test` |
| [TST012](../rules/tests/missing-mirror-test.md) | `tests/missing-mirror-test` | `tests/missing-mirror-test` |
| [TST002](../rules/tests/private-access.md) | `tests/private-access` | `tests/private-access` |
| [TST003](../rules/tests/forbidden-mock.md) | `tests/forbidden-mock` | `tests/forbidden-mock` |
| [TST004](../rules/tests/string-patch-target.md) | `tests/string-patch-target` | `tests/string-patch-target` |
| [TST005](../rules/tests/excess-patches.md) | `tests/excess-patches` | `tests/excess-patches` |
| [TST015](../rules/tests/missing-mock-spec.md) | `tests/missing-mock-spec` | `tests/missing-mock-spec` |
| [TST014](../rules/tests/duplicate-test-double.md) | `tests/duplicate-test-double` | `tests/duplicate-test-double` |
| [TST006](../rules/tests/missing-outcome-check.md) | `tests/missing-outcome-check` | `tests/missing-outcome-check` |
| [TST007](../rules/tests/vacuous-assertion.md) | `tests/vacuous-assertion` | `tests/vacuous-assertion` |
| [TST010](../rules/tests/missing-await-assertion.md) | `tests/missing-await-assertion` | `tests/missing-await-assertion` |
| [TST009](../rules/tests/independent-case-loop.md) | `tests/independent-case-loop` | `tests/independent-case-loop` |
| [TST017](../rules/tests/parameter-dependent-branch.md) | `tests/parameter-dependent-branch` | `tests/parameter-dependent-branch` |
| [TST008](../rules/tests/unbounded-wait.md) | `tests/unbounded-wait` | `tests/unbounded-wait` |
| [TST011](../rules/tests/nondeterministic-data.md) | `tests/nondeterministic-data` | `tests/nondeterministic-data` |
| [TST013](../rules/tests/missing-skip-reason.md) | `tests/missing-skip-reason` | `tests/missing-skip-reason` |
| [TST016](../rules/tests/fixture-shadowing.md) | `tests/duplicate-fixture-name` | `tests/fixture-shadowing` |
| [TST018](../rules/tests/inline-cleanup.md) | `tests/inline-cleanup` | `tests/inline-cleanup` |

### meta

Which exceptions or policy prerequisites are missing or obsolete?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [MET001](../rules/meta/unused-suppression.md) | `meta/unused-suppression` | `meta/unused-suppression` |
| [MET002](../rules/meta/missing-suppression-reason.md) | `meta/missing-suppression-reason` | `meta/missing-suppression-reason` |
| [MET006](../rules/meta/missing-tool-suppression-reason.md) | `meta/missing-tool-suppression-reason` | `meta/missing-tool-suppression-reason` |
| [MET003](../rules/meta/resolved-debt.md) | `meta/resolved-debt` | `meta/resolved-debt` |
| [MET007](../rules/meta/unused-allowance.md) | `meta/unused-allowance` | `meta/unused-allowance` |
| [MET004](../rules/meta/missing-rule-policy.md) | `meta/missing-rule-policy` | `meta/missing-rule-policy` |
| [MET005](../rules/meta/uncovered-package-facade.md) | `meta/uncovered-package-facade` | `meta/uncovered-package-facade` |
