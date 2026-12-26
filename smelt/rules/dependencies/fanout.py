from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class PackageImportFanout(Rule):
    activation = POLICIES["api/excess-package-import-paths"]
    name = "api/excess-package-import-paths"
    code = name
    category = Category.API
    requires = frozenset({Index.IMPORTS, Index.SYNTAX})
    doc = RuleDoc(
        summary="One caller spreads a package API across several import paths.",
        rationale=(
            "Repeated imports of neighboring implementation modules can indicate a "
            "missing package API. The threshold counts distinct target modules "
            "per source file and contracted package, including its facade when mixed "
            "with implementation imports. A path named literally in public, including "
            "'.' for the facade, already has a deliberate API and does not count. "
            "Wildcard grants still count. "
            "Findings include missing static exports and a cycle witness for the "
            "proposed caller/facade edges. Known cycles block bundling advice. "
            "No-cycle-found covers only explicit runtime imports; dynamic imports "
            "and implicit package initialization remain unproven. Discovered tests "
            "and conftest.py also count as outside callers, including configured "
            "test roots inside the package. Test-quality exclusions do not exempt "
            "imports; project exclusions and normal suppressions apply. This does "
            "not change api/missing-facade-export's separate count_tests opt-in for API expansion."
        ),
        bad="# caller.py\nfrom app.users.application.get_user import GetUser\nfrom app.users.application.update_user import UpdateUser\nfrom app.users.application.delete_user import DeleteUser",
        good="# caller.py, after deliberate facade exports are defined\nfrom app.users.application import DeleteUser, GetUser, UpdateUser",
        fix=(
            "Consider exporting the caller's supported API from the package facade. "
            "Use proposed_exports to review missing re-exports. A cycle_check of "
            "cycle blocks bundling: keep the imports or resolve dependency direction "
            "first. No automatic rewrite is performed. List independent entry points "
            "in public. If api/forbidden-module-import enforces all supported paths, "
            "you can omit min_imports_to_bundle. Declare public: ['.'] "
            "to enforce facade-only imports."
        ),
        canonical=(
            "Import a package's API through its facade instead of several "
            "submodule paths"
        ),
        config=(
            "architecture.packages",
            "architecture.import_graph.type_checking",
            "project.test_roots",
        ),
    )
