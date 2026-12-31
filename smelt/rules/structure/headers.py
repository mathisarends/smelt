from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class MisplacedModuleLogger(Rule):
    name = "layout/misplaced-module-logger"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="A module logger is declared outside the block immediately after imports.",
        rationale=(
            "Keeping module loggers together after imports makes logging easy to find "
            "before constants and other module declarations. This opt-in convention "
            "checks direct module-level assignments of logging.getLogger(__name__) "
            "in analyzed source files, including annotated assignments and unshadowed "
            "import aliases. The import section can include future imports, import-only "
            "if blocks and optional imports in try blocks. Comments and blank lines "
            "do not affect placement. Other logger names passed to getLogger, custom "
            "factories, guarded or local assignments and uncertain bindings are outside scope."
        ),
        bad="import logging\n\n_TIMEOUT_SECONDS = 5\n_logger = logging.getLogger(__name__)",
        good="import logging\n\n_logger = logging.getLogger(__name__)\n_TIMEOUT_SECONDS = 5",
        fix=(
            "Place the module logger immediately after the import section and before "
            "constants and other code. Review initialization dependencies before moving "
            "it, and use a reasoned suppression for intentional exceptions. "
            "Enable rules: {layout/misplaced-module-logger: on} to check the convention. "
            "check --fix moves a logger that stands on its own lines and is bound "
            "once; an annotation must only read imports."
        ),
        canonical="Declare the module logger directly after the imports",
        config=("rules", "overrides"),
    )


class ModuleLoggerNameConvention(Rule):
    activation = POLICIES["layout/module-logger-name-convention"]
    name = "layout/module-logger-name-convention"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module logger is bound to a name other than the configured logger name.",
        rationale=(
            "With one name for module loggers, such as logger or _logger, every "
            "module logs the same way and the spelling needs no correction in "
            "review. The rule reports a module-level assignment of "
            "logging.getLogger(__name__) to another name than "
            "rules.layout/module-logger-name-convention.name. Loggers with another name argument, custom "
            "factories and local or conditional assignments are not checked. "
            "Placement belongs to layout/misplaced-module-logger."
        ),
        bad=(
            "# layout/module-logger-name-convention: {name: logger}\n"
            "import logging\n\n"
            "_logger = logging.getLogger(__name__)\n\n\n"
            "def refresh() -> None:\n"
            '    _logger.info("Refreshing the catalog")'
        ),
        good=(
            "import logging\n\n"
            "logger = logging.getLogger(__name__)\n\n\n"
            "def refresh() -> None:\n"
            '    logger.info("Refreshing the catalog")\n\n\n'
            "# a module that already imported another logger as logger\n"
            "import logging\n\n"
            "from app.audit import logger as audit_logger\n\n"
            "logger = logging.getLogger(__name__)"
        ),
        fix=(
            "Rename the binding and update its references, including imports in "
            "other modules; the name passed to getLogger stays __name__. When the "
            "module already binds the configured name to something else, rename "
            "that binding first. Set rules.layout/module-logger-name-convention.name, or the style of a "
            "package override, to enable the rule."
        ),
        canonical="Bind the module logger to the configured logger name",
        config=("rules.layout/module-logger-name-convention.name", "overrides"),
        smell="A module binds logging.getLogger(__name__) to a name other than the configured one.",
        no_smell="A logger name that code outside the project imports; keep it with a reasoned suppression or set the name in a package override.",
        repair="Rename the module logger to the configured name and update its references; resolve a collision with an existing binding first.",
        subject="{name} instead of {module_logger_name}",
    )


class ModuleDocstringConvention(Rule):
    activation = POLICIES["layout/module-docstring-convention"]
    name = "layout/module-docstring-convention"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module docstring is missing or present against the package's module docstring convention.",
        rationale=(
            "A package chooses one module-docstring convention. require: a "
            "consistent module introduction helps readers understand each file's "
            "responsibility, so every analyzed production module needs a "
            "non-empty initial docstring, including empty files, __init__.py and "
            "__main__.py; comments, later strings, bytes, f-strings, blank "
            "docstrings and class/function docstrings do not satisfy it. forbid: "
            "some projects keep module descriptions in their architecture "
            "documentation, so any initial docstring is reported, including empty "
            "strings. allow explicitly exempts a nested package; an omitted policy "
            "adds no requirement. Separately discovered tests and excluded files "
            "are unaffected."
        ),
        bad="# layout/module-docstring-convention: {mode: require}\nVALUE = 1",
        good='"""Constants for the calculation service."""\nVALUE = 1',
        fix="Add a useful module docstring before imports and other statements under require; remove or move the module introduction under forbid. Use a reasoned YAML ignore entry for a file exception. No documentation is generated or deleted automatically.",
        canonical="Follow the package's module docstring convention",
        config=("rules.layout/module-docstring-convention.mode", "overrides"),
    )


class ForbiddenFutureAnnotations(Rule):
    activation = POLICIES["typing/forbidden-future-annotations"]
    name = "typing/forbidden-future-annotations"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="The annotations future import violates a package or Python-version policy.",
        rationale="An explicit source convention can forbid this import. In when-needed mode, a declared Python 3.14+ minimum also makes it a violation because annotations are already deferred by default. The future import still changes runtime representation, so removal requires checking annotation consumers and never happens automatically.",
        bad="from __future__ import annotations\n\nVALUE = 1",
        good="VALUE = 1",
        fix="Follow the declared convention while preserving forward references and runtime behavior. When-needed mode reports unnecessary imports on earlier or unknown targets and forbids the import on declared Python 3.14+ targets. An explicit allow exception can retain a runtime compatibility contract. No automatic rewrite is performed.",
        canonical="Follow the package's from __future__ import annotations policy",
        config=("rules.typing/forbidden-future-annotations.mode", "overrides"),
    )


class RedundantFutureAnnotations(Rule):
    activation = POLICIES["typing/redundant-future-annotations"]
    name = "typing/redundant-future-annotations"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Review an annotations future import with no detected postponement need.",
        rationale="On targets before Python 3.14 or with an unknown minimum, when-needed mode retains imports for quoted and unresolved forward references, TYPE_CHECKING, runtime annotation inspection, decorated definitions and complex annotation expressions. This includes dataclasses and Pydantic models: decoration can consume annotations, so Smelt skips decorated definitions even when removal would work. Check runtime annotation consumers before removing a reported import. Declared Python 3.14+ targets are handled by typing/forbidden-future-annotations.",
        bad="from __future__ import annotations\n\ndef count(value: int) -> int:\n    return value",
        good="def count(value: int) -> int:\n    return value",
        fix="Review whether postponement is part of the module's runtime contract, then remove unnecessary boilerplate and verify types and behavior. On Python 3.12/3.13, an annotations future import is appropriate when the chosen public-first order uses forward references; layout/definition-order preserves eager dependencies when the import is absent. Keep the import if it serves a real purpose; annotate a justified exception if required. Self is only an alternative for methods whose return contract follows the receiver's subclass, such as returning self or constructing cls; a matching class-name annotation alone is insufficient. No Self rewrite is suggested automatically.",
        canonical=(
            "Drop from __future__ import annotations when no annotation needs"
            " postponing"
        ),
        config=("rules.typing/redundant-future-annotations", "overrides"),
    )
