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
            "permitted adapter. Declare exact local entry modules and explicit "
            "Python import roots per extra. Smelt follows unconditional module "
            "and class imports, re-exports and direct literal loader calls. "
            "A named import can also trigger a literal __getattr__ branch that "
            "imports and returns that name from __all__. Other conditionals, "
            "typing guards, fallback handling and function bodies are excluded. "
            "Implicit package initialization, calls into functions and unresolved "
            "loaders can still load dependencies. Verify a minimal installation separately."
        ),
        bad="# app/audio.py, re-exported by app\nimport sounddevice\n\ndef play(data):\n    sounddevice.play(data)",
        good="# app/audio.py\ndef play(data):\n    import sounddevice\n    sounddevice.play(data)",
        fix=(
            "Move the eager re-export out of the protected entry point or load "
            "the SDK inside the optional operation. A function can import "
            "the SDK or its eager adapter locally. The same extra declaration "
            "explains the import to architecture/forbidden-local-import. "
            "Test the entry point without the extra installed."
        ),
        canonical="Keep optional dependencies out of the startup imports of protected entry points",
        config=(
            "architecture.optional_imports",
            "architecture.optional_import_entries",
        ),
        smell="A core entry module needs an extra even before the optional operation runs.",
        no_smell="If the dependency is mandatory, update the packaging metadata and the entry point policy together.",
        repair=(
            "Remove the eager re-export or defer the import until the operation "
            "runs. Smoke-test the entry point without the extra."
        ),
        group_by=("extra", "dependency"),
        subject="{entry}",
    )
