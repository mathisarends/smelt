from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferDeferredAnnotations(Rule):
    name = "typing/prefer-unquoted-annotations"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="An annotation is quoted where deferred evaluation makes quotes unnecessary.",
        rationale=(
            'Quoted annotations such as list["BrowserWorkspaceTab"] are invisible '
            "to rename refactorings, read differently from their neighbors and "
            "need a decision at every forward reference. One module-level from "
            "__future__ import annotations, or a declared Python 3.14+ minimum, "
            "defers every annotation instead. The rule reports one finding per "
            "module that quotes annotations of parameters, returns or annotated "
            "assignments. Strings in Literal, Annotated metadata and runtime "
            "expressions such as cast() are ignored, and tests are not checked. A "
            "package contract with future_annotations: forbid keeps quotes on "
            "targets before 3.14."
        ),
        bad=(
            "class BrowserHandoff(ABC):\n"
            "    @abstractmethod\n"
            '    async def tabs(self) -> list["BrowserWorkspaceTab"]: ...'
        ),
        good=(
            "from __future__ import annotations\n\n"
            "class BrowserHandoff(ABC):\n"
            "    @abstractmethod\n"
            "    async def tabs(self) -> list[BrowserWorkspaceTab]: ..."
        ),
        fix=(
            "Remove the quotes; before Python 3.14 add from __future__ import "
            "annotations first. The import makes every annotation a string at "
            "runtime, so verify runtime consumers such as Pydantic, FastAPI and "
            "dependency injection. check --fix removes the quotes when the import "
            "already exists; the other cases need --unsafe-fixes."
        ),
        canonical="Write annotations without quotes and rely on deferred evaluation",
        config=("rules", "overrides", "project.python_version"),
        smell="An annotation is quoted although the module's annotations are deferred, or one future import would defer them.",
        no_smell="A package that forbids the future import before Python 3.14 keeps its quotes; set future_annotations: forbid for it. Strings in Literal and Annotated metadata are not reported.",
        repair="Remove the quotes; before Python 3.14 add from __future__ import annotations first and verify runtime annotation consumers.",
    )
