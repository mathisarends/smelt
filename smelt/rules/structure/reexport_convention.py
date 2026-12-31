from smelt.analysis.context import Index
from smelt.diagnostics.fixes import (
    FixAvailability,
)
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ReexportConvention(Rule):
    activation = POLICIES["api/reexport-convention"]
    name = "api/reexport-convention"
    code = name
    category = Category.API
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="A package initializer spells a re-export against its configured convention.",
        rationale=(
            "Use rules.api/reexport-convention.mode to give package APIs a consistent spelling. "
            "all reports explicit same-name import aliases and uses __all__ for "
            "the public export list. alias reports ordinary imports named by a "
            "statically resolved __all__ when a same-name alias can mark the "
            "re-export. Existing aliases can coexist with an intentional runtime "
            "export list. The rule considers unique, direct import bindings in "
            "production __init__.py files. Real renames, dotted module imports, "
            "guarded or rebound names and star imports are outside its inference. "
            "Selecting the rule without a style uses all."
        ),
        bad=(
            "# api/reexport-convention: {mode: all}\n"
            "# app/events/__init__.py\n"
            "from .models import Event as Event"
        ),
        good='# app/events/__init__.py\nfrom .models import Event\n\n__all__ = ["Event"]',
        fix=(
            "With all, use a plain import and include the name in __all__ if it "
            "belongs to the public API. With alias, use a same-name alias such as "
            "Event as Event and preserve an intentional runtime export list. "
            "For a package that needs either spelling, set reexports to allow "
            "in a package override with a reason. check --fix adds the same-name "
            "alias, or drops it where __all__ already lists the name; adding the "
            "name to __all__, or creating __all__, changes what star imports "
            "export and needs --unsafe-fixes. A dynamic __all__ is left for a "
            "manual edit."
        ),
        canonical="Follow the package's re-export convention in __init__.py",
        config=("rules", "rules.api/reexport-convention.mode", "overrides"),
    )
