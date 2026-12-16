from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class ForbiddenDocstring(Rule):
    activation = POLICIES["layout/forbidden-docstring"]
    name = "layout/forbidden-docstring"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.ERROR
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A class or function docstring, or a string used as a comment, where the package's docstrings convention forbids it.",
        rationale=(
            "A docstring is a comment the interpreter keeps. Agents write one for "
            "every class and function, paraphrasing the name and the signature, "
            "and the paraphrase drifts from the code. When docstrings are "
            "restricted, the same prose moves into attribute docstrings: strings "
            "after a field that Python discards. The rule does not judge whether "
            "a docstring is useful. docstrings: forbid reports every class and "
            "function docstring and every string statement outside a docstring "
            "position, in analyzed production modules and test modules. "
            "docstrings: api keeps docstrings on what a library documents for its "
            "users: a class or function a package initializer exports, through "
            "__all__ or its public imports and followed through the modules that "
            "pass it on, the public methods and nested classes of such a class, "
            "the attribute docstrings in its body and the attribute docstring of "
            "an exported module-level name. api also keeps the contract an "
            "interface states for its implementations, exported or not: the "
            "docstrings of a class deriving from typing.Protocol and of all its "
            "members, including attribute docstrings and dunder methods such as "
            "__call__, and of an abstract class, one deriving from abc.ABC, using "
            "abc.ABCMeta or declaring an abstractmethod, and its abstract methods. "
            "The concrete methods of an abstract class and the classes and methods "
            "that implement an interface are reported, so the contract is written "
            "once. Test modules never belong to the API. A docstring that code reads at runtime stays when "
            "style.docstring_readers lists the decorator of the function or a "
            "base class of the class, directly or through a project class, for "
            "example harnessed.tool for tool descriptions or pydantic.BaseModel "
            "for schema descriptions; the attribute docstrings of such a class "
            "stay too. allow exempts a more specific package. Module docstrings "
            "belong to layout/module-docstring-convention."
        ),
        bad=(
            "class RetryPolicy:\n"
            '    """Policy that decides how often a request is retried."""\n\n'
            "    attempts: int = 3\n"
            '    """How many attempts are made."""'
        ),
        good="class RetryPolicy:\n    max_attempts: int = 3",
        fix=(
            "Say in code what the docstring says: a name that states the purpose, "
            "types that carry the meaning of values and a test named after the "
            "behavior, then delete the docstring. List decorators and base classes "
            "that read docstrings at runtime in style.docstring_readers. No source "
            "is rewritten. Set style.docstrings to forbid or api, or the option in "
            "a package override, to enable the rule."
        ),
        canonical="Write no class or function docstrings; say it in names, types and tests",
        config=("style.docstrings", "style.docstring_readers", "overrides"),
        smell=(
            "A docstring paraphrases the name and signature it sits on and drifts "
            "from the code, and an attribute docstring is a comment Python "
            "discards."
        ),
        no_smell=(
            "A docstring that code reads at runtime stays by listing its "
            "decorator or base class in style.docstring_readers; under "
            "docstrings: api the exported API and the contracts of Protocols and "
            "abstract methods keep their documentation."
        ),
        repair=(
            "Move what the docstring says into names, types and tests and delete "
            "it, or list the decorator or base class that reads it in "
            "style.docstring_readers."
        ),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        contract = ctx.contracts.policy_for(target.module, "docstrings")
        mode = contract.spec.docstrings if contract else None
        if mode == "forbid":
            return self.doc.canonical
        if mode == "api":
            return (
                "Write docstrings only on exported classes and functions, their"
                " public methods and interface contracts (Protocols, abstract"
                " methods); say the rest in names, types and tests"
            )
        return None
