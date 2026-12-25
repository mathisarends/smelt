# CLI and reports

See the [changelog](../CHANGELOG.md) for new capabilities, fixes and migration notes
by release, including changes to agent workflows and rule defaults.
See the [upgrade guide](upgrading.md#upgrade-to-yaml-version-5) for JSON report changes.

Smelt runs default checks and checks the constraints you declare. For example,
`tests.layout: mirror` activates `tests/misplaced-test`. Use `rules` to add
checks or turn a check off. Use `--select` for one run.
See [rule activation and migration](rule-selection.md) and the
[core rules](rules/README.md) and [library integrations](integrations/README.md) for the decisions and precedence rules.

Use `smelt explain visibility` to list the visibility family. Select individual
checks by full name, such as `visibility/prefer-private-symbol`.

```bash
smelt init                           # draft smelt.yml from the code (also uv workspaces)
smelt init --maintainability         # write source/test reviews by individual name
smelt init --member packages/new    # draft one member under an existing uv workspace root
smelt init --config other.yml       # write the config in that directory
smelt init --schema-file            # also write .smelt.schema.json for offline editors
smelt policy sync                    # refresh shared settings and generated TOML
smelt policy check                   # check the copies without linting
smelt policy show                    # show versions, inherited files and project settings
smelt verify                         # policy, Ruff, formatting and Smelt
smelt verify --staged                # all four checks on the complete Git index
smelt verify --format github         # annotate findings in GitHub Actions
smelt check                          # whole project
smelt check --changed                # only what the working tree introduced since HEAD
smelt check --staged                 # check the actual commit
smelt check --changed --base origin/main --format json
smelt check --changed --format concise  # path:line:col family/finding message -> repair
smelt check --statistics             # findings per rule
smelt check --statistics --by member # findings per uv workspace member
smelt check --strict-coverage         # enable architecture/uncovered-source for this run
smelt check --show-coverage --format json  # include the per-file policy inventory
smelt check --select complexity/excess-attribute-depth           # one rule: its brief, then its findings by decision
smelt check --select complexity/excess-attribute-depth --verbose # the evidence of every finding instead
smelt check --select idioms/fallback-on-falsy-value --fix --unsafe-fixes  # use None-only defaults after review
smelt check --diff                                # preview the safe fixes
smelt check --diff --suggestions                  # also show suggested edits --fix never applies
smelt context app/orders/refund.py app/orders/pay.py  # shared conventions and differences
smelt context app/orders/refund.py --guide   # one instruction per active rule
smelt context app/orders/refund.py --verbose # architecture and current findings
smelt rules                          # core and configured rules by family
smelt rules --integrations           # every library rule, grouped by library
smelt explain pytest                 # list pytest rules with their tests/ names
smelt rules --all                    # every rule and its status
smelt explain architecture           # what each rule detects
smelt explain architecture/forbidden-layer-dependency  # status, smell and repair
smelt explain architecture/forbidden-layer-dependency --verbose  # examples and rationale
smelt rules --unconfigured --counts  # undecided rules, fewest findings first
smelt debt                           # record today's violations as known debt
smelt debt --prune                   # drop debt entries that were fixed
smelt debt --show src/app            # inspect stored debt for a file/directory
smelt debt --show --format json      # inspect the grouped version-3 baseline
smelt config show                    # the resolved config with every active rule
smelt config show --format ruff      # the inherited ruff section as native TOML
smelt config show --sources --format json  # policy inputs, value origins and rule sources
smelt config schema                  # the JSON schema of smelt.yml
smelt skill install                  # install the release's official skill in this project
smelt skill install --force          # replace an older installed skill completely
```

In a uv workspace, `init` writes shared root policy and an independent architecture
draft in every Python member. `init --member PATH` writes just that member's
draft. Paths are workspace-relative; `--force` authorizes overwriting the selected
config targets. All targets are checked before any write.

`debt` from a workspace root maintains one baseline per member plus root debt;
from a member it maintains only that member's baseline. `--prune` never creates a
new member scope. Workspace-wide `debt --show --format json` returns one object
with a `files` map when several baselines are selected; one selected file retains
the normal version-3 document. Stored paths remain workspace-relative.

Normal checks are read-only. The report shows the location, rule, message and
repair. Use `--format text` for source excerpts, import chains and evidence.
`--verbose` expands indirect findings. Clean summaries distinguish a full run
from a comparison and retain suppression and debt counts.

A finding can carry a fix: concrete text edits
with an applicability. `--fix` applies the `safe` fixes of visible findings,
`--fix --unsafe-fixes` also applies `unsafe` ones, and `display` fixes are
suggestions that are never applied. `--diff` prints the same fixes as a unified
diff without writing and exits `1` when there is one; `--diff --suggestions`
adds the `display` fixes for review. The concise and text formats mark fixable
findings with `[fix]`, `[unsafe fix]` or `[suggestion]` and count them in the
summary; JSON findings include `fix` with `applicability`, `description` and
`edits` (`line`, `column`, `end_line`, `end_column`, `original`, `replacement`,
positions as in the finding). An agent can apply an edit as a string
replacement of `original`. `smelt rules --format json` reports per rule whether
its findings carry a fix (`fix`: `always`, `sometimes` or `none`).

Fixes respect selection, scope, suppressions and accepted debt. Each fix is
applied completely or not at all; a fix whose source changed since the check is
skipped, and the result must parse. A fix that overlaps another one is applied
after the next check, then Smelt checks again. JSON reports include `fixes` with
the number of applied fixes, the modified files and skipped fixes with reasons.
Which rules carry fixes, and when a fix is unsafe or only a suggestion, is part
of each rule page. For example, opt-in [idioms/fallback-on-falsy-value](rules/idioms/fallback-on-falsy-value.md) rewrites `parameter or fallback`
to an explicit `is not None` conditional only with `--unsafe-fixes`: falsy
values will be preserved and custom truthiness will no longer be called. Review
intent first. `--unsafe-fixes` alone performs no writes; `--staged` cannot be
combined with `--fix` or `--diff`, and `--suggestions` requires `--diff`.

## Smelt Policy and verification

Install Ruff alongside Smelt with `uv add --dev "smelt-cli[policy]"`.
`smelt verify` runs Ruff lint, Ruff's format check and a full Smelt check
that fails on any finding. It runs from the project root and never requests
fixes, even if Ruff normally applies them. With managed copies it also
checks their contents and that the root configurations extend both files.
If Ruff's `select` drops shared selectors, verification fails and suggests
the [local additions to keep](policy.md#ruff-settings).
Smelt also reports when a project replaces `per-file-ignores`.
Projects without copies skip that step. Exit code 1 means a finding, a
formatting change or policy drift. Exit code 2 means a configuration or
tool error. Use `smelt check` for scoped checks and structured reports.

`smelt verify --staged` runs the full check on the proposed commit, including
unchanged tracked files. It reads staged policy, Ruff settings and source
from one captured index. Ruff needs files on disk, so Smelt temporarily
materializes the repository's tracked regular files. Allow space for that
copy. Symlinks, submodules and untracked files are absent. Keep Ruff
`extend` paths relative and inside the repository. For a fast check of
new Smelt findings alone, use `smelt check --staged`.

To opt in to the [shared conventions](policy.md), extend `.smelt/base.yml`
in `smelt.yml` and run `smelt policy sync` beside `pyproject.toml`.
An existing native Ruff configuration can keep extending `.smelt/ruff.toml`.
The command leaves your project settings alone. It updates the editor schema URL in
each `smelt.yml`, including those of workspace members. Review any existing file
without a recognized header before replacing it with `smelt policy sync --force`.
Use `smelt policy check` to compare just the copies and schema lines against this
release. `smelt policy show` lists the sources and settings declared by the project
and marks [redundant ones](policy.md#redundant-settings), which repeat
a base or a default.
`smelt config show --sources` explains the resolved Smelt configuration.
For a [Ruff section in YAML](policy.md#synchronizing-the-editor), `sync` also
generates the project's `ruff.toml` and both `check` and `verify` detect drift.

## Adopting one rule

`smelt check --select <rule-name>` reports one rule in a view made for
working through it. The rule does not have to be enabled yet.

```text
modeling/prefer-error-name · off in smelt.yml
Name exception classes with an Error suffix and their module errors
  Smell:    An exception class ends in Exception, or a module or package is named
            exception or exceptions.
  No smell: A published name that code outside the project imports or catches; keep it
            with a reasoned suppression.
  Fix:      Rename to the suggested name and update imports, except clauses and exports;
            merge into an existing errors module.

3 findings · 2 files · 2 groups

Kind: class (2)
  app/orders/exceptions.py
    4 ParseException -> ParseError · 9 LoadException -> LoadError

Kind: module (1)
  app/orders/exceptions.py  exceptions -> errors

Done when this command reports no findings. Then enable it: rules: {modeling/prefer-error-name: on}
Details: smelt explain modeling/prefer-error-name · evidence per finding: --verbose
```

A single selected rule that lacks its required policy, is explicitly disabled
or is excluded by `--ignore` reports `Not evaluated` with the reason in this view.
An unconfigured rule that can run with defaults is evaluated for this invocation.
For a skipped single-rule selection, JSON adds `scope.not_evaluated` with
`rule` and `reason` (`missing_policy`, `disabled` or `ignored`). Exit codes
still reflect findings and configuration errors.

Findings that share a decision form a group. Each file
is named once, and the number before a finding is its line. Advice that every
finding repeats is printed once as `Fix`. Accepted debt stays hidden; the counts
name it and `--no-debt` lists it.

A rule without `Smell` and `No smell` text shows its summary and each finding's
message. `--verbose` prints the usual report with the evidence of every finding
and lists the indirect import findings that the usual report counts
under their direct cause. `--format concise`, `--statistics`, the machine formats and a
selection of several rules are unchanged.

`smelt check` exits with `0` for a clean check, `1` for any finding and `2`
for invalid options, a broken configuration or failed analysis. An explicitly
skipped rule can therefore exit with `0`. A mistyped package or missing test
root is a configuration error.
Explicit check paths must exist and contain analyzed source or test files; unknown
`--select`/`--ignore` selectors are usage errors. JSON includes the reporting scope, file
count and active rule names. `--config PATH` works before or after a subcommand.
A stored JSON report explains itself: `scope.mode` is `full`, `changed` or `staged`, and
`comparison` names the requested `base`, the resolved `merge_base`, the
`compared_revision` and `head`, so `passed` from `--changed` reads as "nothing new since
that commit". A full run checks the whole project. JSON check reports use
`schema_version: 4`. `summary.findings` counts both `violations` and
`configuration_diagnostics`. The `hint` of a violation is repair text.
By default `coverage` contains only the mode, completeness, counts, policy hash,
architecture presence, discovery errors and omitted workspace members. Use
`--show-coverage` for the full policy, the per-file inventory and the findings each
YAML `ignore` entry hid (`coverage.ignores`), and the entries an omitted workspace
member kept from being judged (`coverage.unjudged_ignores`). These details include the source and test roots,
workspace members that are not analyzed, module counts per classification, the
composition-root and wiring exemptions, third-party policies per layer, the import
settings (`type_checking`, `transitive`, `cycles`), cross-feature allowances as fields,
and a `policy_hash` that is equal for reports checked under the same resolved config.
The report's `project` names the config, project root and repository root. JSON
finding paths are project-relative; SARIF and GitHub annotation paths are rebased
to the repository root, including when using a nested `--config`.
Findings also carry `member`: a uv workspace member directory, `.` for workspace
root files, or `null` outside a workspace or for findings without a file location.
In text and concise output, `--statistics --by member` counts every finding
under its member. Unattributed findings use `<project>`.
`--by member` requires `--statistics`; the default is `--by rule`.
`smelt context TARGET [TARGET ...]` shows placement, the mirrored test path
and selected instructions for decisions before writing. It resolves policy
without running a check. A target can be a feature, module, existing file or
planned Python or Markdown path. Shared instructions appear once with the targets they
cover. Differences in source or test scope and local limits stay
separate. Use `--guide` for every instruction or `--verbose` for the full
architecture briefing and current findings.

Use `smelt context README.md docs/new.md app/main.py` to plan a mixed edit.
A Markdown target shows its matching [word budget](configuration.md#document-word-budgets),
current count, remaining allowance and active document rules. If no budget
matches, the output says so. `--guide` includes the writing instructions.
In JSON, `document.words` is null for a planned file and `document.remaining`
is negative when the file is over budget. An excluded file is marked as such.

`smelt context TARGET --format json` returns a briefing with `schema_version: 2`.
It includes import settings, allowances and the policy hash. `style` describes
the conventions for the target. Each entry in `rule_details` gives the `state`,
activation source and any exception reason. For production targets, the `--verbose`
view focuses on the source policy. It presents package APIs separately from
style settings. Of the dependency policies it lists only those that concern the
target: the `architecture.importers` entries whose `only` list matches it, the
`architecture.optional_imports` extras that name it as an entry, and the entry
points that load it at startup, with the extras they must not load. One line
counts the others; `--format json` lists them all and adds `loaded_at_startup_by`.
Use `smelt config show --sources` to trace inheritance and review the root and
member files together.

`smelt context TARGET --guide` turns the same policy into instructions for
writing the target, without analyzing the project. Each active rule contributes
one line, rendered from the options that govern the target: the layers it may
import, its positional-parameter limit, the required dataclass options and so
on. Rules whose policy does not reach the target are left out. A source
target also lists the rules for its mirrored test file. A test path lists
only test rules. `--guide --format json` returns `target`, `layer`, `test_path`
and `rules`. Each rule has `rule`, `family`, `applies_to` (`source` or `tests`)
and `instruction`.
With multiple targets, each JSON mode returns an array in argument order.
One target still returns an object. With `--format json`, an exit `2` prints a JSON document as well, so an agent needs no
text parser: `{"schema_version": 4, "status": "error", "error": {...}}` with `kind`
(`usage`, `config` or `analysis`), `message`, the rejected `input` (`option`, `value`)
and, for config errors, the `config` file with each issue's YAML `location`. That covers
argument errors (`--by bogus`, an unknown flag) whenever `--format json` is on the
command line; an invalid `--format` value itself is reported as argparse text.

Schema 2 moves repeated visibility-analysis boundaries from each finding's
`expected.usage_scope` into the report's `usage_scopes` array; findings reference
it with `expected.usage_scope_index`. Finding identities and debt fingerprints are
unchanged by presentation grouping. Text groups related late-import layout/definition-order
findings with their affected lines; JSON retains every finding and adds an
`ordering` group. Text and GitHub output show usage limits once; SARIF retains
them in run properties as `usageScopes`. Text omits empty detail fields.
Text and concise output list a repair repeated verbatim by several findings of
one rule once, below the findings; JSON keeps the hint on every finding.
Projects without architecture configuration have no policy-completeness banner
unless strict coverage is requested. Coverage checks and exit codes still apply.
Concise output omits usage limits and shows the policy-coverage line only when
coverage is incomplete.

Shared tests/unbounded-wait helper findings add `shared_helper` groups with the helper identity,
the exact operation location, one repair and every affected test/call line. Text
and concise output show the repair once. JSON retains the individual findings;
totals, exit behavior, debt identities and suppression scope do not change.
Only visible, compatible findings form a group. Distinct operations in one helper
remain separate, including operations on the same physical line.

tests/missing-outcome-check includes `helper_review` call locations and known inference-limit reasons.
An imported body being unassessed does not mean it lacks assertions. Existing
`tests.assertion_helpers` can express a trusted assertion-helper contract; no
additional helper bodies are inferred. architecture/import-cycle includes `graph_kind` and
`witness_edges` with each selected import's phase.

Valid configurations can produce diagnostics, such as a cycle in
`may_depend_on`. These count as findings and cause exit `1`. JSON lists them
under `configuration_diagnostics` with a path, key and message. SARIF uses
`toolConfigurationNotifications`. GitHub and SARIF mark every finding as
`error`. Current policy diagnostics also apply to scoped and changed checks.
Rule selection, source suppressions and accepted debt do not remove them.

`--changed` checks the base commit (HEAD, or the merge-base with `--base`) with today's
config and reports only violations that are new, wherever they show up. Old violations in
an edited file stay quiet, a new import cycle does not.
Changing an import's comment, formatting or alias does not make its existing boundary
violation new; an additional identical violating import still counts as new.

## Agent skill

The bundled skill uses the project's CLI for rule discovery. `smelt rules`
shows core families, configured integrations and loaded project rules. Totals
cover the visible rules. `smelt rules --integrations` groups the library catalog
by integration. `smelt rules --all` and `smelt rules --format json` keep the full
catalog. Library entries include `integration` and `import_roots` in JSON. `smelt explain <family>` lists what each rule detects.
`smelt explain <rule>` gives the project status, smell and repair. For active
limits and style policies it shows project values (`project_options` in JSON).
An enabled rule can be quiet for a project's minimum Python version. For example,
`pydantic/prefer-copy-replace` cannot report on a Python 3.12 target. The
`Version` lines (`version_notes` in JSON when present) name affected projects
in a workspace. A separate note asks you to check that the replacement has
Pydantic 2.10 or newer when the project's direct dependencies do not guarantee
it. The check still runs on Python 3.13 or newer.
Check local overrides with `smelt context PATH --guide`. Add `--verbose` to an explanation
for examples, rationale and configuration details.
These commands work offline.

```bash
smelt skill install
smelt skill install --destination .codex/skills/smelt
smelt skill install --force
smelt skill install --destination .codex/skills/smelt --force
```

`--destination` is the exact skill directory, relative to the current directory
or absolute; the default is `.agents/skills/smelt`. Installation does not require
`smelt.yml`. It creates missing parents and writes only `SKILL.md` and a
`VERSION` file identifying the installing CLI release. For a global install,
choose your agent's user-level skill directory.

An existing destination is an error unless `--force` is supplied. A forced update
replaces the whole skill, including local edits and obsolete references, without
changing sibling skills. It refuses linked destinations and existing paths that
are not skill directories (a directory containing `SKILL.md`). A failed
replacement restores the previous skill.
Keep project-specific additions in the project's own instructions.

After upgrading `smelt-cli`, rerun the installation command with `--force` and the
same destination. Package upgrades do not silently rewrite installed skills.
Successful installation exits `0`; destination and filesystem errors exit `2`.
Use `smelt config schema` to print the complete editor schema from the installed
release, or `smelt init` to write it alongside a new policy.

See the [upgrade guide](upgrading.md) for `smelt config migrate`.
