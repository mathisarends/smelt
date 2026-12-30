from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class RedundantGetattr(Rule):
    name = "idioms/redundant-getattr"
    code = name
    category = Category.IDIOMS
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A literal getattr or hasattr reads an attribute that the receiver's declared project type always has.",
        rationale=(
            "getattr(obj, 'name', default) and hasattr(obj, 'name') suggest that "
            "the attribute can be missing and hide the access from the type "
            "checker. When every project class of the receiver's declared type "
            "declares the attribute, the plain read behaves the same and stays "
            "checked. The rule reads the type from annotations, constructor calls "
            "and annotated project functions in production modules. Receivers "
            "typed Any, Optional, a type parameter or an outside class stay "
            "quiet, and so do classes with __getattr__ or __slots__. Attributes "
            "added by setattr, monkeypatching or metaclasses are not seen."
        ),
        bad=(
            "def last_activity(entries: tuple[UserMessage | ToolCall, ...]) -> datetime:\n"
            "    latest = datetime.min\n"
            "    for entry in entries:\n"
            '        created_at = getattr(entry, "created_at", None)\n'
            "        if isinstance(created_at, datetime) and created_at > latest:\n"
            "            latest = created_at\n"
            "    return latest"
        ),
        good=(
            "def last_activity(entries: tuple[UserMessage | ToolCall, ...]) -> datetime:\n"
            "    latest = datetime.min\n"
            "    for entry in entries:\n"
            "        if entry.created_at > latest:\n"
            "            latest = entry.created_at\n"
            "    return latest"
        ),
        fix=(
            "Read the attribute directly, and replace hasattr checks by the "
            "branch they guarded. Then drop checks on the value that the declared "
            "type already settles. When the attribute is meant to be optional, "
            "declare it optional in the class and keep the reflection."
        ),
        canonical="Read attributes the declared type guarantees directly instead of through getattr or hasattr",
        config=("rules",),
        smell="getattr or hasattr with a literal name reads an attribute that every declared type of the receiver always has.",
        no_smell="An attribute that is meant to be optional: declare it optional on the class and keep the reflection.",
        repair="Read the attribute directly and replace a hasattr check by the branch it guarded; then drop checks on the value that the declared type settles.",
        subject="{call}({receiver}, '{attribute}')",
    )
