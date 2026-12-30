from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class FacadeExportGap(Rule):
    activation = POLICIES["api/missing-facade-export"]
    name = "api/missing-facade-export"
    code = name
    category = Category.API
    requires = frozenset({Index.IMPORTS, Index.SYNTAX})
    doc = RuleDoc(
        summary="A public implementation name has many outside importers but no package export.",
        rationale=(
            "A name that many modules import from an implementation path is "
            "probably part of the package's API. The rule reports a symbol once "
            "the number of distinct modules outside the package that import it "
            "reaches min_importers_to_export of the package contract. Tests count "
            "only with count_tests: true, and TYPE_CHECKING-only imports never "
            "count. architecture.canonical_exports can name the supported public "
            "export of a definition, which prevents duplicate advice for that "
            "symbol. Frequency suggests an API review, not a requirement to "
            "expand the public API, and only analyzed code is counted."
        ),
        bad=(
            "# app/browser/__init__.py is empty\n"
            "# Three outside modules each use:\n"
            "from app.browser.base import BrowserEvents"
        ),
        good=(
            "# After reviewing ownership and initialization behavior:\n"
            "# app/browser/__init__.py\nfrom .base import BrowserEvents\n"
            "__all__ = ['BrowserEvents']\n"
            "# callers\nfrom app.browser import BrowserEvents"
        ),
        fix=(
            "Review whether the name belongs in the package API or whether "
            "callers should move. The finding lists the importers and other "
            "public export paths. It also says whether the export would close an "
            "import cycle; no-cycle-found covers explicit imports only and does "
            "not prove that initialization is safe."
        ),
        canonical=(
            "Export implementation names that many outside modules import "
            "from their package"
        ),
        config=("architecture.packages", "architecture.canonical_exports"),
    )
