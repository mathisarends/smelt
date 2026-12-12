from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ForbiddenImporter(Rule):
    activation = POLICIES["ARC015"]
    code = "ARC015"
    name = "architecture/forbidden-importer"
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="A module imports a dependency reserved for other direct importers.",
        rationale="A shared layer can contain an adapter and its clients. Only the adapter needs to know the SDK. Match a dependency and its descendants by whole dotted segments on direct production imports, including local imports and resolved literal loaders. With only, a module name is exact and a trailing .** includes its subtree. An empty list forbids all direct callers. All matching policies apply independently of other boundaries.",
        bad="# app/skills/other.py\nfrom yaml import safe_load",
        good="# app/skills/other.py\nfrom app.skills.files import read_document",
        fix="Route the operation through a permitted module, or move the dependency-specific code into that module.",
        canonical="Import restricted dependencies directly only in their declared adapters",
        config=("architecture.importers", "architecture.import_graph.type_checking"),
        smell="A caller bypasses the module that owns the dependency.",
        no_smell="If ownership changed, update the exact importer and its reason in the policy.",
        repair="Call a permitted adapter or move the integration there.",
        group_by=("dependency",),
        subject="{dependency}",
    )
