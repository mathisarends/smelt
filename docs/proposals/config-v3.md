# Smelt configuration v3

**Accepted design.** Read the
[standalone billing example](billing-v3.yml) alongside the
[rule catalog decision](rule-catalog.md). The [current CLI](../configuration.md)
reads this format. The example shows a single project. The
[capability checklist](#capability-checklist-for-the-v3-schema) also covers
larger projects and inherited settings.

## Where a decision belongs

| Section | Responsibility |
| --- | --- |
| `project` | Source and test roots, package discovery, exclusions, workspace layout and an optional Python target. Read the minimum from package metadata unless explicitly overridden. |
| `architecture` | Layers, features, dependencies, workspace boundaries, the import graph and public package APIs. A caller's access to a package belongs to its API contract. |
| `style` | Conventions a maintainer can state directly, such as import spelling, module names, annotation policy, reexports or required dataclass options. |
| `tests` | Test layout and discovery, paths that forbid mocks, test exclusions and shared evidence about helpers. |
| `rules` | Additional checks, individual limits and severity choices. A bare severity is sufficient for a rule with no custom parameters. |
| `overrides` | Local conventions and rule settings for a matching production package. Keep `match`, nest conventions under `style` and use the same `rules` syntax as at the root. |
| `ignore` | Exceptions with a reason and a module or path scope. Keep exceptions separate from source exclusions. |

`version: 3` identifies the configuration format. The example needs no
`extends`, `plugins` or `debt`. Projects that share a policy, load local
rules or track accepted findings still need those capabilities.

## Activation

1. **Default** checks protect baseline integrity. Existing prerequisites
   still apply. Strict coverage remains an explicit guard. Once enabled,
   narrower selection, overrides and ignores cannot weaken it.
2. **Policy** checks follow a declared constraint in its scope. The policy
   supplies the expectation. Smelt supplies the default severity. Naming the
   rule again is useful only to change its effective setting.
3. **Explicit** checks express additional preferences. Enabling a rule by
   name requires any mandatory policy input. Installing a framework, loading a
   plugin or providing analysis context alone does not opt into its checks.

In the example, `may_depend_on: []` bars the domain from depending on other
layers. Only `third_party: {default: deny}` adds the external restriction.
Both conditions report `architecture/forbidden-layer-dependency`. An empty
allowlist has meaning. So do `public: []` and `max: 0`.

`tests.layout: mirror` governs **where existing tests live**.
`tests/missing-mirror-test` separately asks **whether a corresponding test file
exists** for a module with behavior. Neither check measures behavior coverage.
`frameworks/prefer-pydantic-model` applies only inside `billing.adapters.http`.

A rule has **one severity per effective scope**. A package that adjusts only
a threshold keeps the inherited severity. A parameter-only root entry uses
the catalog severity when it has no inherited severity. An override never
enables a check in sibling packages. A broad selector may cap or disable
active rules. It cannot opt a project into a whole family.

## Intentional losses in the breaking change

- The [five merged decisions](rule-catalog.md#five-shared-decisions) have
  no independently selectable subchecks or per-case severities. A project
  that only checked public attributes cannot ask for just that part of
  `visibility/prefer-private-symbol`. An attribute boundary still defines
  which accesses count as external.
- `complexity/inline-call-argument` covers the three existing expression
  forms together. These are awaited arguments, eager comprehensions and
  recognized aggregate calls over generators. Retire `style.call_argument_kinds`.
  Keep the existing inference limits and one severity. There is no replacement
  expression filter.
- Individual selectors use full names. Retire numeric codes, code prefixes,
  superseded names and the `imports` family. Recheck the membership of
  surviving family selectors, including `visibility`.
- Inline exceptions name a full rule and give a reason. Retire blanket,
  family and file-level directives. Move file exceptions to reasoned YAML
  entries. Remove `suppressions.require_reason`. An explicit `true` is
  redundant and `false` requires a decision during migration.

In an isolated checkout of Smelt at `f6f48fd3`, removing just the
`[await]` filter while keeping `complexity/inline-call-argument: warning`
exposed **40 additional warnings in 20 files**, covering 36 comprehensions
and four aggregate calls. Review and address those sites during migration.
Do not lower the severity or baseline the new findings to obtain a pass.

## Capability checklist for the v3 schema

The following are compatibility requirements and proposed placements for
advanced cases. The exact syntax beyond the billing example remains open.

| Existing v2 surface | What the v3 design needs to preserve |
| --- | --- |
| `extends`, workspace members, `style.overrides` | Apply bases in order, then root, owning member and closest applicable package. Preserve relative paths, member ownership, reasons for weaker member settings and the distinction between an omitted setting and an empty collection. Move `style.overrides` to `overrides`. |
| `plugins` | Keep local rules addressable by qualified names. Check for namespace collisions with new built-in families such as `api`. |
| `project` | Keep `root_packages`, `source_roots`, `test_roots`, reasoned exclusions, `workspace`, `workspace_layout` and `python_version`. |
| `architecture` | Keep `layers`, `features`, `cross_feature`, `shared`, `composition_root`, `wiring`, `members`, `importers`, `optional_imports`, `import_graph`, `packages` and `canonical_exports`. Preserve public entry points, per-consumer symbol permissions, facade thresholds and test access. |
| `style.imports` | Accept the short spelling in the example. Retain a long form such as `imports: {style: relative, max_relative_level: 2}` for projects that allow two dots. |
| `style` conventions | Preserve `forbidden_names`, `private_modules`, `file_naming`, `module_docstrings`, `reexports`, `future_annotations`, `str_enum_values`, `dataclass_options`, `forbidden_class_affixes`, `bases`, `errors`, `type_dispatch`, `public_attribute_boundary` and `private_attribute_boundary`. Preserve reasons on inherited values. |
| `style` analysis options | Keep `navigation`, `module_import_exemptions`, `third_party_reexports` and `ordering`, including safe fix controls. Preserve the difference between specifying options and selecting a rule. Move `anonymous_dict_min_keys` to `modeling/anonymous-dict-return.min_keys`. |
| `tests` | Preserve `layout`, `mirror`, `mirror_exclude`, `mirror_suffixes`, `quality_exclude`, `forbidden_mock_paths`, `assertion_helpers` and `timeout_helpers`. Keep mirror exclusions independent of test-quality exclusions. |
| Test rule parameters | Preserve `skip_reason_pattern`, `duplicate_test_double_min_modules` and `repeated_cleanup.min_tests` under their respective rules. Repeated cleanup groups lifecycles across tests. The default checks individual cleanups. |
| `rules`, `ignore` and `debt` | Keep rule limits, explicit disables, severity caps, justified exceptions, scoped paths and modules, and separate member baselines. Protect finding identity when converting debt. |

## Migration checks

Run [the v3 rule review](../configuration.md#reviewing-the-v3-rule-catalog)
against the current v2 configuration before changing selectors. The review
covers rule choices and exceptions. Preview the conversion with `smelt config migrate` before using `--write`.

- Resolve settings **per scope** before collapsing a group. Equal severities
  alone do not prove equal coverage. Flag partial selections, different
  severities and changes to implicit activation, including a formerly
  attribute-only `public_attribute_boundary` setting.
- Review narrow exceptions even when the name change looks mechanical.
  An exception for a private module could now also hide a forbidden module
  name on the same path. Never expand an inline or YAML exception silently.
- A package override still only adjusts rules for production findings.
  Keep test and project settings at the appropriate wider scope. An exception
  for a test file belongs in a path-scoped YAML entry.
- Distinguish configuration from activation. For example, `ordering.fix`
  alone currently does not enable `layout/definition-order`. Do not silently
  turn a passive option into an active rule when moving parameters.
- Check `off`, `on`, explicit zero, empty collections, inheritance and
  package boundaries. Neither a missing prerequisite nor a disabled rule
  should be mistaken for an implicit default.
- Preview changes before writing. Reject unsupported legacy inputs with
  actionable errors. Compare effective checks, severities, suppressions and
  debt in the native and Python paths, including changed and staged checks.
