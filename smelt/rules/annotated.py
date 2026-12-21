from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class DuplicateAnnotatedType(Rule):
    name = "typing/duplicate-annotated-type"
    code = name
    category = Category.TYPING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Three or more functions repeat the same inline Annotated parameter contract.",
        rationale="Repeated bounds, patterns and aliases can drift. This opt-in hint compares the base type and all ordered metadata structurally in one module, ignoring formatting. It resolves typing and typing_extensions imports, skips overload declarations and counts each function once. Existing type aliases, shadowed wrappers and repeated parameters of one function stay quiet. Identical constraints alone cannot establish shared meaning.",
        bad="def read(slug: Annotated[str, Path(min_length=1)]): ...\ndef update(slug: Annotated[str, Path(min_length=1)]): ...\ndef remove(slug: Annotated[str, Path(min_length=1)]): ...",
        good="_Slug = Annotated[str, Path(min_length=1)]\n\ndef read(slug: _Slug): ...\ndef update(slug: _Slug): ...\ndef remove(slug: _Slug): ...",
        fix="If the parameters should evolve together, define a module-local alias. Check evaluation timing and whether sharing one metadata object affects runtime behavior. Keep unrelated inputs independent.",
        canonical="Review identical Annotated parameter contracts repeated across functions",
        config=("rules", "overrides"),
    )
