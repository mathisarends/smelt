from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ImportStyle(Rule):
    activation = POLICIES["layout/import-style-convention"]
    name = "layout/import-style-convention"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        before_edit=True,
        summary="An import does not follow the package's declared relative/absolute style.",
        rationale=(
            "A predictable import style makes ownership easier to read. With relative "
            "style and max_relative_level: 1, local imports use one dot; parent and "
            "cross-root imports stay absolute. Deeper relative imports can be explicitly "
            "allowed. The closest package override supplies the style, else "
            "rules.layout/import-style-convention. No style is enforced without one, and this rule "
            "never changes bindings. Tests and support files in project.test_roots "
            "follow the same dot limit, including zero dots for absolute style. "
            "Test roots need not be importable packages, so absolute test imports "
            "are always accepted and test imports are never rewritten."
        ),
        bad="# app/storage/service.py, relative style with maximum 1\nfrom app.storage.models import Record\nfrom ..domain import Entity",
        good="# app/storage/service.py\nfrom .models import Record\nfrom app.domain import Entity",
        fix=(
            "Use a relative import within the configured dot limit, otherwise use "
            "an absolute import. Preserve aliases and update references if converting "
            "an import statement changes its binding. check --fix rewrites the "
            "module of a from-import, which keeps every binding; a plain import "
            "statement is left for a manual edit. A module with a __main__ guard "
            "outside a package's __main__.py gets only a suggestion for relative "
            "imports. Keep absolute imports for scripts run by path or use python -m."
        ),
        canonical="Follow the package's relative/absolute import style",
        config=(
            "rules.layout/import-style-convention",
            "overrides",
            "architecture.import_graph.type_checking",
            "project.test_roots",
        ),
    )
