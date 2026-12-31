from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class PreferPackageImport(Rule):
    name = "api/prefer-facade-import"
    code = name
    category = Category.API
    requires = frozenset({Index.SYNTAX})
    activation = POLICIES["api/prefer-facade-import"]
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="Prefer an existing package re-export over an implementation import.",
        rationale=(
            "Importing names from a common package keeps callers independent of "
            "implementation paths and allows related imports to be combined. The "
            "rule reports a from-import when an ancestor __init__.py re-exports "
            "every imported name publicly, directly and under the same name, and "
            "suggests the nearest such package allowed by the caller's import rules. Production imports inside that "
            "package are excluded, while tests are checked. Conditional, star and "
            "dynamic exports are outside this check. Installed packages are "
            "checked only when rules.api/prefer-facade-import.third_party lists them."
        ),
        bad=(
            "# app/observation/__init__.py exports Observe and Snapshot\n"
            "# app/client.py\nfrom app.observation import Observe\n"
            "from app.observation.models import Snapshot"
        ),
        good=(
            "# app/client.py\nfrom app.observation import Observe, Snapshot\n"
            "# api/prefer-facade-import: {third_party: [fastapi]}\nfrom fastapi import APIRouter"
        ),
        fix=(
            "Use the suggested package import and combine it with an existing "
            "import from there. Check initializer side effects and dependency "
            "cycles first. check --fix --unsafe-fixes rewrites the import."
        ),
        canonical=(
            "Import names through the package that re-exports them, not their"
            " implementation module"
        ),
        config=(
            "rules",
            "architecture.import_graph.type_checking",
            "project.test_roots",
            "rules.api/prefer-facade-import.third_party",
        ),
    )
