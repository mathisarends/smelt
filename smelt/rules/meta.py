from smelt.analysis.context import Index
from smelt.diagnostics.fixes import (
    FixAvailability,
)
from smelt.diagnostics.violation import Category

from .activation import POLICIES
from .base import Rule, RuleDoc


class _EngineRule(Rule):
    category = Category.META
    scope = "project"
    enabled_by_default = True


class UnusedSuppression(_EngineRule):
    name = "meta/unused-suppression"
    code = name
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary=(
            "An inline suppression or YAML ignore entry hides nothing, or a "
            "suppression names an unknown identifier."
        ),
        rationale=(
            "Stale suppressions hide future violations on the same line and make readers "
            "believe there is an exception where there is none."
            " Inline exceptions require one full rule name and a reason. "
            "File exceptions belong in a reasoned YAML ignore entry. After a "
            "complete check, an ignore entry that hid no finding is reported too, "
            "such as one whose paths match no file. In an entry that is in use, each "
            "path and module that hid no finding is reported on its own. Selecting "
            "meta/unused-suppression alone checks inline comments against the project's "
            "enabled rules. Selecting other rules with it limits that audit to those "
            "rules. Use a full check for YAML ignore entries. Limited runs do "
            "not judge entries, and neither do runs that skip the entry's rule or a rule it "
            "depends on. For example, meta/uncovered-package-facade only has findings "
            "when api/prefer-facade-import runs. In a uv workspace with an omitted "
            "member, entries that can match its files and entries for rules that read "
            "other modules are not judged. `--show-coverage` names them and the member. "
            "A package under `project.exclude` with a reason does not count as omitted."
        ),
        bad="import os  # smelt: ignore[architecture/forbidden-layer-dependency] -- legacy",
        good="import os",
        fix=(
            "Remove an unused comment or ignore entry, or the single path or module "
            "the finding names. When the finding names the line it missed, move the directive there, or put "
            "`# smelt: ignore[<rule>] -- <reason>` on its own line directly "
            "above the statement. `smelt check --fix` rewrites the retired `ignore-next`. Check the intended scope before renaming "
            "a retired selector. An invalid directive never hides a finding."
        ),
        canonical="Remove suppressions that no longer match a finding",
        smell="A suppression is stale or names an unknown rule.",
        no_smell=(
            "A suppression still matches. Selecting this rule alone checks inline "
            "comments only. Run smelt check --show-coverage for YAML ignore entries."
        ),
        config=("rules", "ignore"),
    )


class SuppressionWithoutReason(_EngineRule):
    name = "meta/missing-suppression-reason"
    code = name
    doc = RuleDoc(
        summary="An inline suppression without a `-- reason`.",
        rationale=(
            "Every exception to the architecture should explain itself, so the next "
            "person (or agent) knows whether it can be removed."
        ),
        bad="from app.infra import Db  # smelt: ignore[architecture/forbidden-layer-dependency]",
        good="from app.infra import Db  # smelt: ignore[architecture/forbidden-layer-dependency] -- migration tracked in #123",
        fix="Append ` -- <reason>` to the comment.",
        canonical="Give every smelt suppression comment a -- reason",
        config=("rules", "ignore"),
    )


class PreferInlineSuppression(_EngineRule):
    name = "meta/prefer-inline-suppression"
    code = name
    enabled_by_default = False
    doc = RuleDoc(
        summary="A YAML ignore entry covers only a few places that a comment can cover.",
        rationale=(
            "An ignore entry for a file also hides every later finding of its rule "
            "there, and a reader of the code never sees the exception. A comment "
            "covers one statement and stands beside it. This opt-in rule reports an entry for one rule "
            "whose paths and modules all name single Python files and whose hidden "
            "findings lie at one to three places in total. Entries with a wildcard "
            "or a directory describe a group of files and stay in YAML. So do entries for "
            "a rule family, for findings without a line, such as file names and document "
            "budgets, for layout/forbidden-comment, which accepts no comment as an "
            "exception, and for rules that judge a whole module and report it at "
            "its first import or definition: api/excess-package-import-paths, "
            "api/reexport-only-module, complexity/excess-module-imports, "
            "complexity/excess-private-definitions and layout/module-docstring-convention. "
            "Only a check of the whole project judges entries."
        ),
        example_language="yaml",
        bad=(
            "ignore:\n"
            "  - rule: layout/forbidden-docstring\n"
            "    paths: [tests/test_tools.py]\n"
            "    reason: Proves that no docstring reaches the model."
        ),
        good=(
            "# tests/test_tools.py\n"
            "# smelt: ignore[layout/forbidden-docstring] -- Proves that no docstring reaches the model.\n"
            '"""Developer documentation."""'
        ),
        fix=(
            "Write `# smelt: ignore[<rule>] -- <reason>` on its own line directly "
            "above each statement the finding lists, then remove the entry. Check first "
            "whether the code can follow the rule instead. No file is rewritten."
        ),
        canonical=(
            "Write an exception for up to three places as a smelt comment beside the code; "
            "keep YAML ignore entries for whole files and groups of files"
        ),
        smell="An ignore entry names a file to excuse one line of it.",
        no_smell=(
            "The entry covers a directory, a file name, a limit for the whole module "
            "or more than three places. Exclude generated files in project.exclude, "
            "because their generator drops the comment."
        ),
        config=("rules", "ignore"),
    )


class MissingToolSuppressionReason(Rule):
    name = "meta/missing-tool-suppression-reason"
    code = name
    category = Category.META
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A noqa, type: ignore or other tool suppression without a reason.",
        rationale=(
            "Silencing a linter or type checker is the quickest way to a passing "
            "result, and the directive records only that a finding was hidden, not "
            "why. Without the reason a reviewer cannot tell a known stub defect from "
            "a real bug, or decide when the suppression can go. This opt-in rule "
            "reports `noqa`, `ruff: noqa`, `flake8: noqa`, `type: ignore`, "
            "`pyright: ignore`, `mypy: ignore-errors`, `mypy: disable-error-code` "
            "and `pylint: disable`/`disable-next` comments in production modules, "
            "tests and test support files, with or without codes. A file-level directive is one finding "
            "on its line. Text after the directive counts as the reason, for "
            "example ` -- stub is wrong, see #123`, as does a comment block directly "
            "above the line that says more than further directives. Pylint reads "
            "`--` and the words after it as message names. Separate the reason "
            "with another `#` for both `disable` and `disable-next`. A reason above "
            "a multi-line statement only counts when it ends right above the "
            "directive's line. `pragma: no cover`, `fmt:` and smelt's own "
            "suppressions are out of scope; meta/missing-suppression-reason covers "
            "the latter. Whether the suppression is still needed remains each "
            "tool's job (`RUF100`, `--warn-unused-ignores`). Files excluded in "
            "`project.exclude`, such as generated code, are not checked."
        ),
        bad="def log(id):  # pylint: disable=redefined-builtin -- public keyword\n    return id",
        good=(
            "def log(id):  # pylint: disable=redefined-builtin # public keyword\n"
            "    return id\n\n"
            "result = client.fetch()  "
            "# type: ignore[no-any-return] -- the SDK stub returns Any, see #123"
        ),
        fix=(
            "Fix the reported problem so the directive can go. When the suppression "
            "must stay, append ` # <reason>` for Pylint or ` -- <reason>` for "
            "noqa and type ignores. You can also put the reason on "
            "the comment line above. No source is rewritten. Enable rules: "
            "{meta/missing-tool-suppression-reason: on}, or select meta/missing-tool-suppression-reason."
        ),
        canonical="Give every noqa and type ignore a -- <reason> and every Pylint suppression a # <reason>",
        config=("rules", "project.exclude"),
    )


class RedundantExclusion(_EngineRule):
    name = "meta/redundant-exclusion"
    code = name
    doc = RuleDoc(
        summary="A project exclusion repeats a path already ignored by Git.",
        rationale=(
            "Smelt skips untracked files ignored by repository .gitignore files. "
            "Repeating the path in project.exclude can keep hiding code after "
            "the Git rule changes. A full check reports literal paths and directory "
            "trees such as build/** when Git ignores the path or an ancestor and "
            "the index contains no matching files. Other globs, local Git excludes, "
            "non-Git projects and scoped checks are outside this check."
        ),
        bad="project:\n  exclude:\n    build/**: Generated files already ignored by build/ in .gitignore.",
        good="project:\n  exclude:\n    tests/fixtures/**: Versioned examples of violations.",
        fix="Remove the redundant entry from project.exclude and keep the .gitignore rule.",
        canonical="Keep project.exclude for paths that Git leaves in the inventory",
        config=("project.exclude",),
        example_language="yaml",
    )


class MissingRulePolicy(_EngineRule):
    name = "meta/missing-rule-policy"
    code = name
    doc = RuleDoc(
        summary="An explicitly enabled rule is missing the policy it needs in its scope.",
        rationale=(
            "An explicitly enabled rule can appear to enforce a convention even "
            "when its required policy does not reach the setting's scope. A rule "
            "named without any matching policy is a configuration error; this "
            "rule covers the narrower case. On full checks, it "
            "reports effective rule settings with no applicable public, "
            "min_imports_to_bundle, min_importers_to_export or import style policy "
            "for api/forbidden-module-import, api/excess-package-import-paths, api/missing-facade-export or layout/import-style-convention respectively. "
            "It uses the declared "
            "policy and setting scope, independent of the number of source findings. "
            "Public and bundling contracts can govern callers across the project. "
            "An explicit public: [] is a policy. Changed, staged, and path-scoped "
            "checks skip this rule. CLI selection alone does not count as a setting."
        ),
        bad=(
            "style:\n  overrides:\n"
            "    api: {match: app.api, imports: {style: absolute}}\n"
            "    jobs: {match: app.jobs, rules: {layout/import-style-convention: on}}"
        ),
        good=(
            "style:\n  overrides:\n"
            "    api: {match: app.api, imports: {style: absolute}}\n"
            "    jobs:\n      match: app.jobs\n      imports: {style: relative}\n"
            "      rules: {layout/import-style-convention: on}"
        ),
        fix=(
            "Configure the named policy for the intended scope. Remove the explicit "
            "rule setting or set it to off where the convention should not apply."
        ),
        canonical="Configure the policy that an explicitly enabled rule needs",
        config=("rules", "style.imports", "overrides", "architecture.packages"),
        example_language="yaml",
    )


class UncoveredPackageFacade(_EngineRule):
    name = "meta/uncovered-package-facade"
    code = name
    doc = RuleDoc(
        summary="A package facade cannot supply names that api/prefer-facade-import is enabled to check.",
        rationale=(
            "api/prefer-facade-import only reports an implementation import "
            "when an ancestor initializer already re-exports every imported name. "
            "Where the facade is empty or partial, an enabled api/prefer-facade-import passes without "
            "checking anything. On full checks, this rule counts distinct outside "
            "production modules whose effective api/prefer-facade-import setting is explicit and that "
            "import public names from an implementation module that no eligible "
            "facade can supply. The evidence goes to the nearest enclosing package "
            "with an initializer outside the caller; package-internal, test, "
            "initializer, private, star and facade imports do not count. Imports "
            "of modules declared in architecture.wiring also stay out of the count. "
            "api/prefer-facade-import ignore entries exclude their callers. It reports the package once "
            "its callers exceed max (default 2). A facade with its own active "
            "api/missing-facade-export threshold is left to that rule. "
            "Changed, staged and path-scoped checks skip this rule."
        ),
        bad=(
            "# app/jobs/__init__.py is empty\n"
            "# app/api.py, app/cli.py and app/web.py each contain:\n"
            "from app.jobs.worker import start, stop"
        ),
        good=(
            "# app/jobs/__init__.py\nfrom .worker import start, stop\n\n"
            '__all__ = ["start", "stop"]'
        ),
        fix=(
            "Review whether to re-export these names. Re-exports can change "
            "import-time behavior. For an intentionally facade-less package, add an "
            "ignore entry for meta/uncovered-package-facade matching the package with a reason."
        ),
        canonical="Re-export from package facades the names other modules import",
        config=("architecture.wiring", "rules", "ignore"),
    )


class _ProjectScopeRule(Rule):
    category = Category.META
    scope = "project"
    requires = frozenset({Index.FILES, Index.MODEL})


class UnknownProjectRulePackage(_ProjectScopeRule):
    name = "meta/unknown-project-rule-package"
    code = name
    activation = POLICIES[name]
    doc = RuleDoc(
        summary="An enabled project rule names a missing package or module.",
        rationale=(
            "A rename can silently remove every target of in_package. A full check "
            "looks up the exact dotted name in the production inventory, including "
            "namespace packages. A similarly prefixed sibling cannot satisfy it."
        ),
        bad='classes.named("Helper").in_package("app.old_core")',
        good='classes.named("Helper").in_package("app.core")',
        fix="Update in_package to the current dotted name or retire the obsolete rule.",
        canonical="Point project rules at existing production packages or modules",
        config=("extensions", "rules", "project.exclude"),
    )


class UnusedProjectRuleExclusion(_ProjectScopeRule):
    name = "meta/unused-project-rule-exclusion"
    code = name
    activation = POLICIES[name]
    doc = RuleDoc(
        summary="An exclusion removes no eligible source from an enabled project rule.",
        rationale=(
            "An old exception can hide future code. A full check verifies each "
            "excluding_package argument within the rule's member, layer and package. "
            "An exclusion covered by a broader exclusion is redundant. A source "
            "counts even if it contains no violation."
        ),
        bad='classes.named("Helper").in_package("app.core").excluding_package("app.ui")',
        good='classes.named("Helper").in_package("app.core")',
        fix="Remove the redundant exclusion or point it at the intended subtree.",
        canonical="Exclude only subtrees that the project rule would otherwise check",
        config=("extensions", "rules", "project.exclude"),
    )


class EmptyProjectRuleScope(_ProjectScopeRule):
    name = "meta/empty-project-rule-scope"
    code = name
    requires = _ProjectScopeRule.requires | {Index.SYNTAX}
    activation = POLICIES[name]
    doc = RuleDoc(
        summary="An enabled project rule reaches no production source.",
        rationale=(
            "Valid member, layer and package names can still have an empty intersection. "
            "A full check considers rule settings and exclusions. A package files "
            "requirement needs a package initializer. For code checks scoped to a "
            "workspace member, empty files, docstrings, pass and ellipses alone "
            "cannot stand in for the moved code. No violation is required."
        ),
        bad='classes.named("Helper").in_package("app.core").excluding_package("app.core")',
        good='classes.named("Helper").in_package("app.core")',
        fix="Review the combined scopes, exclusions and local rule settings or retire the rule.",
        canonical="Give each enabled project rule at least one production source to check",
        config=("extensions", "rules", "project.exclude"),
    )


class EmptyProjectRuleTarget(_ProjectScopeRule):
    name = "meta/empty-project-rule-target"
    code = name
    requires = _ProjectScopeRule.requires | {Index.SYNTAX}
    activation = POLICIES[name]
    doc = RuleDoc(
        summary="A project requirement matches no class in its scope.",
        rationale=(
            "After a rename, a method requirement can stop checking any class. "
            "A full check looks for at least one class matching the selected names "
            "or suffixes after scopes, exclusions and local settings apply. "
            "A class counts even when it already provides the required method. "
            "Forbidden names and words may be absent."
        ),
        bad='classes.named("OldHandler").method("handle").is_async()',
        good='classes.named("AgentHandler").method("handle").is_async()',
        fix="Update the class selector or its scope, or retire the obsolete requirement.",
        canonical="Keep each class requirement attached to at least one class in its scope",
        config=("extensions", "rules", "project.exclude"),
    )


class UnusedAllowance(_EngineRule):
    name = "meta/unused-allowance"
    code = name
    enabled_by_default = False
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="No observed cross-feature dependency uses a default-deny allowance.",
        rationale="A long list can be necessary. Review each allowance against distinct importer and target pairs under the configured type-only and transitive policies. A full check with complete coverage can identify an unused entry. Partial checks, omitted members, exclusions and unresolved relevant loads cannot establish absence. Overlapping matches stay visible in the detailed coverage report and never trigger removal advice. Static analysis cannot observe every runtime dependency or future use.",
        bad="allow: ['domain -> application']  # no matching edge",
        good="allow: []  # after confirming the permission is obsolete",
        fix="Review the usage report with the policy owner. Keep and document intended future access. Remove only obsolete permissions and rerun the full check.",
        canonical="Keep cross-feature allowances tied to observed or documented planned dependencies",
        config=(
            "architecture.cross_feature.allow",
            "architecture.cross_feature.dependencies",
            "architecture.cross_feature.exposes",
            "architecture.import_graph.transitive",
            "architecture.import_graph.type_checking",
        ),
        smell="A permission survived the last use of a dependency.",
        no_smell="Keep a planned integration with a comment explaining why the permission is reserved.",
        repair="Review the permission with its owner before changing it.",
        subject="{key}",
    )
