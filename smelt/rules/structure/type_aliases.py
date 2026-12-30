from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferTypeStatement(Rule):
    name = "typing/prefer-type-statement"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.ALWAYS
    doc = RuleDoc(
        summary="A type alias is a plain assignment on a Python 3.12+ target.",
        rationale=(
            "Pixel = Annotated[int, ...] looks like any other module variable. "
            "type Pixel = Annotated[int, ...] says that the name is a type, and "
            "the value can refer to classes defined further down. The rule "
            "reports a module-level assignment whose value can only be a type, "
            "such as Annotated[...], Literal[...] or a union with None, when the "
            "Python minimum is 3.12 or newer. Values that can be ordinary "
            "objects, such as Names = list[str], stay quiet. So do aliases that "
            "the module uses at run time, for example in isinstance or as a call "
            "argument. Ruff's UP040 reports the TypeAlias annotation but not the "
            "plain assignment."
        ),
        bad=(
            "from typing import Annotated, Literal\n\n"
            'Pixel = Annotated[int, "px"]\n'
            'State = Literal["checked", "unchecked"]'
        ),
        good=(
            "from typing import Annotated, Literal\n\n"
            'type Pixel = Annotated[int, "px"]\n'
            'type State = Literal["checked", "unchecked"]'
        ),
        fix=(
            "Write type before the name. check --fix --unsafe-fixes applies the "
            "edit, except for pydantic.Field metadata. In other modules, "
            "get_args(Alias) then returns an empty tuple and isinstance(value, "
            "Alias) raises TypeError, so check runtime consumers. Compare "
            "generated OpenAPI and tool schemas, because Pydantic can publish the "
            "alias name under $defs. If a published schema would change, keep the "
            "assignment with a reasoned suppression."
        ),
        canonical="Declare type aliases with a type statement (type Pixel = Annotated[...])",
        config=("rules", "overrides", "project.python_version"),
    )
