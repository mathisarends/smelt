from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class DeepPackageReexport(Rule):
    name = "api/deep-reexport"
    code = name
    category = Category.API
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A package initializer re-exports a name through a deeper import path.",
        rationale=(
            "When a package re-exports a name from a descendant module, every intervening "
            "package should expose it through its initializer. Each step in the export "
            "chain crosses one package boundary, so a subpackage can move its "
            "implementation without changing the parent initializer. The opt-in rule "
            "checks unconditional relative and absolute from-imports in production "
            "__init__.py files when the source "
            "module and the immediate subpackage initializer are in the project. "
            "Static __all__ identifies exports when present. Otherwise, imported "
            "bindings without a leading underscore count as public, including "
            "same-name aliases. Guarded or rebound bindings, star imports and "
            "dynamic export lists are outside its inference. A verified "
            "architecture.canonical_exports target identifies an intentional "
            "public entry point. Only that exact public name is exempt."
        ),
        bad=(
            "# app/__init__.py\n"
            "from .runtime.hooks import ExecuteTool\n\n"
            '__all__ = ["ExecuteTool"]'
        ),
        good=(
            "# app/runtime/__init__.py\n"
            "from .hooks import ExecuteTool\n\n"
            '__all__ = ["ExecuteTool"]\n\n'
            "# app/__init__.py\n"
            "from .runtime import ExecuteTool\n\n"
            '__all__ = ["ExecuteTool"]'
        ),
        fix=(
            "Expose the imported names from the immediate subpackage, then import them "
            "from that package in the parent initializer. Apply the same pattern at "
            "each deeper package boundary. Preserve the parent's public aliases and "
            "review name collisions and import cycles before editing."
        ),
        canonical="Re-export through the immediate subpackage's initializer",
        config=("rules", "architecture.canonical_exports"),
        smell="A package initializer re-exports a name from a module inside a subpackage, bypassing that subpackage's initializer.",
        no_smell="Guarded or rebound imports, star imports and dynamic export lists are not reported.",
        repair="Export the names from the immediate subpackage's initializer and import them from that package; repeat at each deeper boundary.",
        subject="{names} via {package}",
    )
