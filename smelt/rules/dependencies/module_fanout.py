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
            "Many independent project dependencies can signal that a module "
            "coordinates too many responsibilities. The rule counts the distinct "
            "project modules that a module imports directly. Direct siblings, the "
            "module's own package facade, the standard library and third-party "
            "packages do not count, but subpackages do. Initializers and declared "
            "composition roots are exempt by default. The check cannot spot a "
            "module that does too much with siblings alone."
        ),
        bad="# app/client.py\nfrom app.users.read import Read\nfrom app.users.write import Write\nfrom app.billing.pay import Pay",
        good="# app/client.py, after deliberate facade review\nfrom app.users import Read, Write\nfrom app.billing import Pay",
        fix=(
            "Split a cohesive responsibility into its own module or depend on "
            "deliberate package facades. Set max on the rule entry to change the "
            "limit of 20. module_import_exemptions names the exempt kinds of "
            "modules: facades and composition_root by default, and wiring if you "
            "add it."
        ),
        canonical=(
            "Keep project imports outside the current package within the limit; split modules "
            "by responsibility"
        ),
        config=(
            "rules.complexity/excess-module-imports.exemptions",
            "overrides",
            "rules",
            "architecture.composition_root",
            "architecture.import_graph.type_checking",
        ),
    )
