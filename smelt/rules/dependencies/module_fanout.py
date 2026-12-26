from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ModuleImportFanout(Rule):
    activation = POLICIES["complexity/excess-module-imports"]
    name = "complexity/excess-module-imports"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="A module imports too many project modules outside its own package.",
        rationale=(
            "Many independent project dependencies can signal that a module coordinates "
            "too many responsibilities. Unlike api/excess-package-import-paths, this review counts distinct "
            "direct target modules across every project root package, without requiring "
            "a contract on each target package. Direct siblings and the caller's own "
            "package facade do not count. A subpackage has its own boundary, so "
            "imports of it or its modules still count. This check cannot spot a "
            "module doing too much with siblings alone. Repeated imports and multiple symbols "
            "from one module count once. Facade re-exports count at the facade path "
            "used by the caller, not at their defining modules. Standard-library and "
            "third-party imports never count; TYPE_CHECKING imports follow the existing "
            "architecture.import_graph.type_checking policy. Initializers and declared "
            "composition roots are exempt by default. Review the responsibilities "
            "of the caller before combining dependencies."
        ),
        bad="# app/client.py\nfrom app.users.read import Read\nfrom app.users.write import Write\nfrom app.billing.pay import Pay",
        good="# app/client.py, after deliberate facade review\nfrom app.users import Read, Write\nfrom app.billing import Pay",
        fix=(
            "Split a cohesive responsibility into its own module or depend on deliberate "
            "package facades. Review import cycles and initializer side effects before "
            "adding re-exports. No automatic rewrite is performed. Enable it with "
            "rules: {complexity/excess-module-imports: {state: on, max: 15}}; "
            "max defaults to 20, zero is supported, and an entry in a style "
            "override's rules refines it for that package. module_import_exemptions "
            "defaults to [facades, composition_root]. Projects can limit imports even in "
            "wiring modules. Add wiring to the list to exempt modules declared under "
            "architecture.wiring, as the shared policy does. An empty list checks all modules."
        ),
        canonical=(
            "Keep project imports outside the current package within the limit; split modules "
            "by responsibility"
        ),
        config=(
            "style.module_import_exemptions",
            "overrides",
            "rules",
            "architecture.composition_root",
            "architecture.import_graph.type_checking",
        ),
    )
