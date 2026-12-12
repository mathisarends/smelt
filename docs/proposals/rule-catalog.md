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
| [ARC001](../rules/ARC001.md) | `architecture/layer-boundary` | `architecture/forbidden-layer-dependency` |
| [ARC003](../rules/ARC003.md) | `architecture/forbidden-third-party-import` | `architecture/forbidden-layer-dependency` |
| [ARC002](../rules/ARC002.md) | `architecture/cross-feature-import` | `architecture/cross-feature-import` |
| [ARC005](../rules/ARC005.md) | `architecture/shared-imports-feature` | `architecture/shared-imports-feature` |
| [ARC006](../rules/ARC006.md) | `architecture/composition-root-leak` | `architecture/composition-root-leak` |
| [ARC015](../rules/ARC015.md) | `architecture/forbidden-importer` | `architecture/forbidden-importer` |
| [ARC017](../rules/ARC017.md) | `architecture/eager-optional-import` | `architecture/eager-optional-import` |
| [ARC009](../rules/ARC009.md) | `architecture/member-boundary` | `architecture/member-boundary` |
| [ARC010](../rules/ARC010.md) | `architecture/undeclared-member-dependency` | `architecture/undeclared-member-dependency` |
| [ARC004](../rules/ARC004.md) | `architecture/import-cycle` | `architecture/import-cycle` |
| [ARC011](../rules/ARC011.md) | `architecture/unknown-layer` | `architecture/unknown-layer` |
| [ARC012](../rules/ARC012.md) | `architecture/unclassified-module` | `architecture/unclassified-module` |
| [ARC013](../rules/ARC013.md) | `architecture/uncovered-source` | `architecture/uncovered-source` |

### api

Which entry points and names does a package expose, and how should callers use them?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [ARC014](../rules/ARC014.md) | `architecture/missing-required-module` | `api/missing-required-module` |
| [ARC007](../rules/ARC007.md) | `architecture/non-public-module-import` | `api/forbidden-module-import` |
| [ARC016](../rules/ARC016.md) | `architecture/forbidden-symbol-import` | `api/forbidden-symbol-import` |
| [ARC008](../rules/ARC008.md) | `architecture/missing-facade-export` | `api/missing-facade-export` |
| [IMP001](../rules/IMP001.md) | `imports/excess-package-imports` | `api/excess-package-import-paths` |
| [IMP004](../rules/IMP004.md) | `imports/prefer-package-import` | `api/prefer-facade-import` |
| [VIS011](../rules/VIS011.md) | `visibility/deep-package-reexport` | `api/deep-reexport` |
| [VIS012](../rules/VIS012.md) | `visibility/foreign-package-reexport` | `api/foreign-reexport` |
| [VIS008](../rules/VIS008.md) | `visibility/reexport-convention` | `api/reexport-convention` |
| [VIS003](../rules/VIS003.md) | `visibility/misplaced-dunder-all` | `api/misplaced-dunder-all` |
| [LAY010](../rules/LAY010.md) | `layout/reexport-only-module` | `api/reexport-only-module` |

### visibility

Which symbols should be public, and who may use private implementation details?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [VIS001](../rules/VIS001.md) | `visibility/internal-public-member` | `visibility/prefer-private-symbol` |
| [VIS002](../rules/VIS002.md) | `visibility/internal-public-module-symbol` | `visibility/prefer-private-symbol` |
| [VIS004](../rules/VIS004.md) | `visibility/internal-public-attribute` | `visibility/prefer-private-symbol` |
| [VIS009](../rules/VIS009.md) | `visibility/test-only-public-function` | `visibility/prefer-private-symbol` |
| [VIS010](../rules/VIS010.md) | `visibility/test-only-public-attribute` | `visibility/prefer-private-symbol` |
| [VIS005](../rules/VIS005.md) | `visibility/foreign-private-access` | `visibility/foreign-private-access` |
| [VIS006](../rules/VIS006.md) | `visibility/redundant-private-delegate` | `visibility/redundant-private-delegate` |

### layout

How are files named and declarations, imports and documentation organized?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [LAY001](../rules/LAY001.md) | `layout/forbidden-module-name` | `layout/module-name-convention` |
| [LAY003](../rules/LAY003.md) | `layout/forbidden-private-module` | `layout/module-name-convention` |
| [LAY009](../rules/LAY009.md) | `layout/redundant-module-name` | `layout/redundant-module-name` |
| [LAY007](../rules/LAY007.md) | `layout/file-name-convention` | `layout/file-name-convention` |
| [LAY013](../rules/LAY013.md) | `layout/workspace-layout-convention` | `layout/workspace-layout-convention` |
| [IMP003](../rules/IMP003.md) | `imports/forbidden-import-style` | `layout/import-style-convention` |
| [LAY004](../rules/LAY004.md) | `layout/definition-order` | `layout/definition-order` |
| [LAY006](../rules/LAY006.md) | `layout/callee-before-caller` | `layout/callee-before-caller` |
| [LAY011](../rules/LAY011.md) | `layout/misplaced-module-logger` | `layout/misplaced-module-logger` |
| [LAY005](../rules/LAY005.md) | `layout/misplaced-static-helper` | `layout/misplaced-static-helper` |
| [LAY008](../rules/LAY008.md) | `layout/misplaced-private-constant` | `layout/misplaced-private-constant` |
| [LAY002](../rules/LAY002.md) | `layout/module-docstring-convention` | `layout/module-docstring-convention` |
| [IDM005](../rules/IDM005.md) | `idioms/missing-interface-docstring` | `layout/missing-interface-docstring` |
| [LAY012](../rules/LAY012.md) | `layout/redundant-comment` | `layout/redundant-comment` |

### complexity

Where does one expression, function or module take on too much work or repeat existing logic?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [CPX001](../rules/CPX001.md) | `complexity/excess-attribute-depth` | `complexity/excess-attribute-depth` |
| [CPX002](../rules/CPX002.md) | `complexity/inline-call-argument` | `complexity/inline-call-argument` |
| [CPX008](../rules/CPX008.md) | `complexity/inline-constructor-receiver` | `complexity/inline-constructor-receiver` |
| [CPX005](../rules/CPX005.md) | `complexity/forbidden-nested-conditional` | `complexity/forbidden-nested-conditional` |
| [CPX006](../rules/CPX006.md) | `complexity/excess-comprehension-loops` | `complexity/excess-comprehension-steps` |
| [CPX003](../rules/CPX003.md) | `complexity/excess-positional-parameters` | `complexity/excess-positional-parameters` |
| [CPX010](../rules/CPX010.md) | `complexity/excess-constructor-parameters` | `complexity/excess-constructor-parameters` |
| [CPX007](../rules/CPX007.md) | `complexity/excess-constructor-decisions` | `complexity/excess-constructor-decisions` |
| [IMP002](../rules/IMP002.md) | `imports/excess-module-imports` | `complexity/excess-module-imports` |
| [VIS007](../rules/VIS007.md) | `visibility/excess-private-definitions` | `complexity/excess-private-definitions` |
| [CPX004](../rules/CPX004.md) | `complexity/duplicate-function` | `complexity/duplicate-function` |
| [CPX009](../rules/CPX009.md) | `complexity/duplicate-parameter-group` | `complexity/duplicate-parameter-group` |

### modeling

How are domain values, classes and errors represented?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [MOD002](../rules/MOD002.md) | `modeling/forbidden-class-affix` | `modeling/forbidden-class-affix` |
| [MOD009](../rules/MOD009.md) | `modeling/duplicate-class-name` | `modeling/duplicate-class-name` |
| [MOD007](../rules/MOD007.md) | `modeling/prefer-project-base-class` | `modeling/prefer-project-base-class` |
| [MOD013](../rules/MOD013.md) | `modeling/prefer-error-name` | `modeling/prefer-error-name` |
| [MOD008](../rules/MOD008.md) | `modeling/prefer-domain-exception` | `modeling/prefer-domain-exception` |
| [MOD004](../rules/MOD004.md) | `modeling/str-enum-value-convention` | `modeling/str-enum-value-convention` |
| [MOD001](../rules/MOD001.md) | `modeling/redundant-str-enum-value` | `modeling/redundant-str-enum-value` |
| [MOD003](../rules/MOD003.md) | `modeling/prefer-str-enum-discriminator` | `modeling/prefer-str-enum-discriminator` |
| [MOD006](../rules/MOD006.md) | `modeling/missing-dataclass-option` | `modeling/missing-dataclass-option` |
| [MOD005](../rules/MOD005.md) | `modeling/dataclass-field-mutation` | `modeling/dataclass-field-mutation` |
| [MOD011](../rules/MOD011.md) | `modeling/mutable-field-in-frozen-dataclass` | `modeling/mutable-field-in-frozen-dataclass` |
| [MOD010](../rules/MOD010.md) | `modeling/implicit-duration-unit` | `modeling/implicit-duration-unit` |
| [MOD012](../rules/MOD012.md) | `modeling/parallel-record-fields` | `modeling/parallel-record-fields` |
| [TYP007](../rules/TYP007.md) | `typing/anonymous-tuple-type` | `modeling/anonymous-tuple-record` |
| [TYP009](../rules/TYP009.md) | `typing/anonymous-dict-type` | `modeling/anonymous-dict-return` |

### typing

How do annotations and signatures express a contract?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [TYP001](../rules/TYP001.md) | `typing/forbidden-future-annotations` | `typing/forbidden-future-annotations` |
| [TYP002](../rules/TYP002.md) | `typing/redundant-future-annotations` | `typing/redundant-future-annotations` |
| [TYP006](../rules/TYP006.md) | `typing/prefer-deferred-annotations` | `typing/prefer-unquoted-annotations` |
| [TYP005](../rules/TYP005.md) | `typing/duplicate-literal-type` | `typing/duplicate-literal-type` |
| [TYP010](../rules/TYP010.md) | `typing/duplicate-enum-literal` | `typing/literal-duplicates-enum` |
| [TYP011](../rules/TYP011.md) | `typing/unstructured-kwargs` | `typing/implicit-keyword-contract` |
| [IDM011](../rules/IDM011.md) | `idioms/implicit-keyword-arguments` | `typing/implicit-keyword-contract` |
| [TYP008](../rules/TYP008.md) | `typing/prefer-inline-type-parameters` | `typing/prefer-inline-type-parameters` |
| [TYP004](../rules/TYP004.md) | `typing/deprecated-async-contextmanager-return` | `typing/deprecated-async-contextmanager-return` |

### idioms

Which local Python expression or statement makes the behavior clearer?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [IDM001](../rules/IDM001.md) | `idioms/bundled-instance-assignment` | `idioms/bundled-instance-assignment` |
| [IDM010](../rules/IDM010.md) | `idioms/conditional-dict-unpacking` | `idioms/conditional-dict-unpacking` |
| [TYP003](../rules/TYP003.md) | `typing/implicit-optional-default` | `idioms/fallback-on-falsy-value` |
| [IDM008](../rules/IDM008.md) | `idioms/loop-invariant-collection` | `idioms/loop-invariant-collection` |
| [IDM002](../rules/IDM002.md) | `idioms/prefer-match-type-dispatch` | `idioms/prefer-match-type-dispatch` |
| [IDM003](../rules/IDM003.md) | `idioms/prefer-callable-instance` | `idioms/prefer-callable-instance` |
| [IDM006](../rules/IDM006.md) | `idioms/missing-broad-except-reason` | `idioms/missing-broad-except-reason` |
| [IDM004](../rules/IDM004.md) | `idioms/redundant-name-alias` | `idioms/redundant-name-alias` |
| [IDM007](../rules/IDM007.md) | `idioms/duplicate-narrowing-assert` | `idioms/duplicate-narrowing-assert` |
| [IDM009](../rules/IDM009.md) | `idioms/redundant-getattr` | `idioms/redundant-getattr` |

### frameworks

Which conventions depend on a particular library?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [FWK001](../rules/FWK001.md) | `frameworks/prefer-secret-type` | `frameworks/prefer-secret-type` |
| [FWK005](../rules/FWK005.md) | `frameworks/forbidden-settings-default` | `frameworks/forbidden-settings-default` |
| [FWK006](../rules/FWK006.md) | `frameworks/prefer-pydantic-model` | `frameworks/prefer-pydantic-model` |
| [FWK002](../rules/FWK002.md) | `frameworks/redundant-dishka-provider` | `frameworks/redundant-dishka-provider` |
| [FWK003](../rules/FWK003.md) | `frameworks/fastapi-canon-wire-model-in-router` | `frameworks/fastapi-canon-contract-in-router` |
| [FWK004](../rules/FWK004.md) | `frameworks/fastapi-canon-error-in-router` | `frameworks/fastapi-canon-contract-in-router` |

### tests

What behavior do tests check, and how independent and repeatable are their scenarios?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [TST001](../rules/TST001.md) | `tests/misplaced-test` | `tests/misplaced-test` |
| [TST012](../rules/TST012.md) | `tests/missing-mirror-test` | `tests/missing-mirror-test` |
| [TST002](../rules/TST002.md) | `tests/private-access` | `tests/private-access` |
| [TST003](../rules/TST003.md) | `tests/forbidden-mock` | `tests/forbidden-mock` |
| [TST004](../rules/TST004.md) | `tests/string-patch-target` | `tests/string-patch-target` |
| [TST005](../rules/TST005.md) | `tests/excess-patches` | `tests/excess-patches` |
| [TST015](../rules/TST015.md) | `tests/missing-mock-spec` | `tests/missing-mock-spec` |
| [TST014](../rules/TST014.md) | `tests/duplicate-test-double` | `tests/duplicate-test-double` |
| [TST006](../rules/TST006.md) | `tests/missing-outcome-check` | `tests/missing-outcome-check` |
| [TST007](../rules/TST007.md) | `tests/vacuous-assertion` | `tests/vacuous-assertion` |
| [TST010](../rules/TST010.md) | `tests/missing-await-assertion` | `tests/missing-await-assertion` |
| [TST009](../rules/TST009.md) | `tests/independent-case-loop` | `tests/independent-case-loop` |
| [TST017](../rules/TST017.md) | `tests/parameter-dependent-branch` | `tests/parameter-dependent-branch` |
| [TST008](../rules/TST008.md) | `tests/unbounded-wait` | `tests/unbounded-wait` |
| [TST011](../rules/TST011.md) | `tests/nondeterministic-data` | `tests/nondeterministic-data` |
| [TST013](../rules/TST013.md) | `tests/missing-skip-reason` | `tests/missing-skip-reason` |
| [TST016](../rules/TST016.md) | `tests/duplicate-fixture-name` | `tests/fixture-shadowing` |
| [TST018](../rules/TST018.md) | `tests/inline-cleanup` | `tests/inline-cleanup` |

### meta

Which exceptions or policy prerequisites are missing or obsolete?

| Previous code | Previous name | Agreed name |
| --- | --- | --- |
| [MET001](../rules/MET001.md) | `meta/unused-suppression` | `meta/unused-suppression` |
| [MET002](../rules/MET002.md) | `meta/missing-suppression-reason` | `meta/missing-suppression-reason` |
| [MET006](../rules/MET006.md) | `meta/missing-tool-suppression-reason` | `meta/missing-tool-suppression-reason` |
| [MET003](../rules/MET003.md) | `meta/resolved-debt` | `meta/resolved-debt` |
| [MET007](../rules/MET007.md) | `meta/unused-allowance` | `meta/unused-allowance` |
| [MET004](../rules/MET004.md) | `meta/missing-rule-policy` | `meta/missing-rule-policy` |
| [MET005](../rules/MET005.md) | `meta/uncovered-package-facade` | `meta/uncovered-package-facade` |
