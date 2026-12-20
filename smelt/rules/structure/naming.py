from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.config.models import POLICY_DEFAULTS
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc
from smelt.rules.common import readable_list


class ModuleNameConvention(Rule):
    activation = POLICIES["layout/module-name-convention"]
    name = "layout/module-name-convention"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.ERROR
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        before_edit=True,
        summary="A module or package violates a declared naming convention.",
        rationale="Generic names such as utils hide responsibility. A separate private_modules policy can also forbid leading underscores on modules and packages. Each restriction applies only where declared. Python entry points keep their reserved names. Private functions and attributes are unaffected.",
        bad="app/utils.py\napp/_service.py",
        good="app/durations.py\napp/service.py",
        fix="Choose a descriptive permitted module name and update imports and exports. No files are renamed automatically.",
        canonical="Follow the module and package naming policy",
        config=("style.forbidden_names", "style.private_modules", "overrides"),
        example_language="text",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        instructions = []
        names = ctx.config.structure.forbidden_names
        if names:
            instructions.append(
                f"Never name a module or package {readable_list(names, conjunction='or')}; name it after what it does"
            )
        contract = ctx.contracts.policy_for(target.module, "private_modules")
        if contract and contract.spec.private_modules == "forbid":
            instructions.append(
                "Name modules and packages without a leading underscore"
            )
        return ". ".join(instructions) or None


class ForbiddenClassAffix(Rule):
    activation = POLICIES["modeling/forbidden-class-affix"]
    name = "modeling/forbidden-class-affix"
    code = name
    category = Category.MODELING
    default_severity = Severity.ERROR
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A class definition uses a prefix or suffix forbidden by the naming policy.",
        rationale=(
            "BaseService and MessageBase name a position in an inheritance "
            "hierarchy rather than the abstraction's responsibility. A "
            "responsibility-based name such as Service keeps that implementation "
            "choice out of the name. The affix does not itself create dependency "
            "coupling, and inheritance can be intentional, so this is an opt-in "
            "naming convention rather than a correctness check or an inheritance "
            "ban. It checks all class definitions in production modules, "
            "including private, nested and local classes. The default forbids Base, "
            "including a class named Base. To choose other affixes, set "
            "style.forbidden_class_affixes at the project or package level. "
            "After leading underscores, a configured prefix must be followed by an "
            "uppercase letter or underscore and a suffix must follow a non-empty "
            "name. Matching is case-sensitive, so Data, Database and Metadata "
            "remain valid with Data configured. An empty list lifts the restriction. Imports, aliases, "
            "base-class expressions, function names and test files are outside "
            "scope; inheriting from an imported BaseModel is allowed."
        ),
        bad=(
            "class BaseRepository:\n    ...\n\n"
            "class _MessageBase:\n    ...\n\n"
            "class SqlRepository(BaseRepository):\n    ..."
        ),
        good=(
            "class Repository:\n    ...\n\n"
            "class Message:\n    ...\n\n"
            "class SqlRepository(Repository):\n    ..."
        ),
        fix=(
            "Choose a name describing the class's responsibility or contract, "
            "then update references and deliberate exports. Preserve inheritance "
            "where it serves the design. A more specific package rule can "
            "disable the convention for compatibility, or a reasoned suppression "
            "can preserve a published name. No symbols are renamed "
            "automatically. Enable with rules: "
            "{modeling/forbidden-class-affix: error}, globally or in a "
            "style override, or --select modeling/forbidden-class-affix."
        ),
        canonical="Name classes after their responsibility without a forbidden prefix or suffix",
        config=("rules", "style.forbidden_class_affixes", "overrides"),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        contract = ctx.contracts.policy_for(target.module, "forbidden_class_affixes")
        affixes = (
            POLICY_DEFAULTS.forbidden_class_affixes
            if contract is None
            else contract.spec.forbidden_class_affixes
        )
        if not affixes:
            return None
        names = readable_list(affixes, conjunction="or")
        return f"Name classes after their responsibility without these prefixes or suffixes: {names}"


class DuplicateModulePrefix(Rule):
    name = "layout/duplicate-module-prefix"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.HINT
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A caller imports sibling modules with the same filename prefix.",
        rationale=(
            "A repeated first word can name a responsibility that belongs in one "
            "module or package. Smelt groups source files in the same package by "
            "their first underscore-separated word, case-sensitively. Each name "
            "must have at least two nonempty parts. A production module other "
            "than __init__.py must directly import at least two distinct members. "
            "The import graph resolves aliases and relative imports and respects "
            "architecture.import_graph.type_checking. Tests, transitive imports, "
            "package names and dunder filenames do not count. Smelt reports one "
            "hint per package and prefix on the first participating module in "
            "lexical order. The evidence lists each caller and its imports. "
            "Shared callers alone cannot establish that the modules belong together."
        ),
        bad=(
            "app/auth/oauth_popup.py\napp/auth/oauth_state_cookies.py\n"
            "app/auth/router.py  (imports both)"
        ),
        good="app/auth/oauth.py\napp/auth/router.py",
        fix=(
            "Drop redundant context first. Keep related definitions together in "
            "one module when practical. If they need separate files, consider "
            "a package such as oauth/popup.py and oauth/cookies.py. Check imports "
            "and public exports before moving code. No files are moved automatically."
        ),
        canonical="Review a shared filename prefix when callers import sibling modules together",
        config=("rules", "overrides", "architecture.import_graph.type_checking"),
        example_language="text",
    )


class ExcessModuleNameParts(Rule):
    name = "layout/excess-module-name-parts"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        before_edit=True,
        summary="A module filename has more underscore-separated parts than allowed.",
        rationale=(
            "A long name may repeat context from the package or describe several "
            "responsibilities. Smelt counts nonempty parts of the filename stem. "
            "Leading, trailing and repeated underscores add no parts. For example, "
            "_oauth_popup.py has two parts. Packages, dunder modules and separately "
            "discovered tests are outside scope."
        ),
        bad="app/oauth/oauth_state_cookies.py",
        good="app/oauth/cookies.py",
        fix=(
            "Remove context already supplied by the package. Combine related "
            "definitions in one module, or group separate responsibilities in "
            "a package. Keep names descriptive and update imports and exports. "
            "Set max on the rule or in a package override (default 2, minimum 1)."
        ),
        canonical="Keep module filenames within the configured part limit",
        config=("rules", "overrides"),
        example_language="text",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str:
        limit, _ = ctx.contracts.threshold(target.module, "max_module_name_parts")
        noun = "part" if limit == 1 else "parts"
        return f"Use at most {limit} {noun} in module filenames, counting words separated by underscores"


class RedundantModuleName(Rule):
    name = "layout/redundant-module-name"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A module filename repeats context already supplied by an ancestor package.",
        rationale=(
            "cars.application.car_exporter repeats the cars context; "
            "cars.application.exporter keeps the responsibility visible without "
            "restating the path. This opt-in review checks a whole ancestor "
            "package name at either underscore-delimited end of a module name, "
            "including across intervening layer packages. It also recognizes a "
            "single regular trailing s (cars/car, purchase_orders/purchase_order). "
            "It does not infer irregular plurals or strip ss, us, is, ies, ses, "
            "xes, zes, ches or shes endings. Leading underscores are preserved. "
            "Substrings, names with no remaining responsibility, package names, "
            "dunder modules and separately discovered tests are outside scope. "
            "Source-root directory names are not package context. Findings are "
            "advisory because repetition may serve a published API or domain meaning."
        ),
        bad="backend/features/cars/application/car_exporter.py",
        good="backend/features/cars/application/exporter.py",
        fix=(
            "Review the shorter filename and update imports and facade exports "
            "when renaming. An occupied module/package name is not suggested. "
            "No files are renamed automatically. Enable with rules: "
            "{layout/redundant-module-name: hint}, globally or in a style override, "
            "or --select layout/redundant-module-name. Use a package off override or a reasoned "
            "file suppression for intentional public names."
        ),
        canonical="Do not repeat the package name in a module file name",
        config=("rules", "overrides"),
        example_language="text",
        smell="A module file name repeats the name of a package above it, as in cars/application/car_exporter.py.",
        no_smell="A repetition that carries domain meaning or is a published import path; keep it with a reasoned file suppression or a package override set to off.",
        repair="Rename the file to the suggested shorter name and update imports and facade exports.",
        subject="rename to {suggested_name}",
    )
