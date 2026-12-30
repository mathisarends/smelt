from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class EagerOptionalImport(Rule):
    activation = POLICIES["architecture/eager-optional-import"]
    name = "architecture/eager-optional-import"
    code = name
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="Loading an entry module eagerly imports an optional dependency.",
        rationale=(
            "An optional SDK can break basic imports or CLI help even behind a "
            "permitted adapter. Declare the protected entry modules and the "
            "import roots of each extra. The rule follows the unconditional "
            "module-level and class-level imports of an entry module, including "
            "re-exports, and reports the shortest path to the optional "
            "dependency. Imports in function bodies, under a condition or in "
            "fallback handling do not count. Implicit package initialization, "
            "calls into functions and unresolved loaders can still load the "
            "dependency, so verify a minimal installation separately."
        ),
        bad="# app/audio.py, re-exported by app\nimport sounddevice\n\ndef play(data):\n    sounddevice.play(data)",
        good="# app/audio.py\ndef play(data):\n    import sounddevice\n    sounddevice.play(data)",
        fix=(
            "Move the eager re-export out of the protected entry point or load "
            "the SDK inside the optional operation. If Ruff PLC0415 then reports "
            "the local import, keep the exception there with a reason naming the "
            "extra. Test the entry point without the extra installed."
        ),
        canonical="Keep optional dependencies out of the startup imports of protected entry points",
        config=(
            "architecture.optional_imports",
            "architecture.optional_import_entries",
        ),
        smell="A core entry module needs an extra even before the optional operation runs.",
        no_smell="If the dependency is mandatory, update the packaging metadata and the entry point policy together.",
        repair=(
            "Remove the eager re-export or defer the import. For Ruff PLC0415, "
            "use TID253 for an always-lazy SDK or document the one import that "
            "needs the extra. Smoke-test the entry point without it."
        ),
        group_by=("extra", "dependency"),
        subject="{entry}",
    )
