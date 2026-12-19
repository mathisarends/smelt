from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc
from smelt.rules.common import readable_list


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
            "a docstring is useful. docstrings: interfaces keeps the contract an "
            "interface states for its implementations, because whoever implements "
            "or calls it has no code to read: the docstrings of a class deriving "
            "from typing.Protocol and of all its members, including attribute "
            "docstrings and dunder methods such as __call__, and of an abstract "
            "class, one deriving from abc.ABC, using abc.ABCMeta or declaring an "
            "abstractmethod, and its abstract methods. Every other class and "
            "function docstring and every string statement outside a docstring "
            "position is reported, in analyzed production modules and test "
            "modules. That includes the concrete methods of an abstract class and "
            "the classes and methods that implement an interface, so the contract "
            "is written once. docstrings: forbid reports the interfaces too; where "
            "layout/missing-interface-docstring is on, it is a configuration "
            "error. A docstring that code reads at runtime stays when "
            "style.docstring_readers lists the decorator of the function or a "
            "base class of the class, directly or through a project class, for "
            "example harnessed.tool for tool descriptions or pydantic.BaseModel "
            "for schema descriptions; the attribute docstrings of such a class "
            "stay too. Where a library reads the class docstring but not the "
            "strings after its fields, style.attribute_docstring_readers lists "
            "the bases whose subclasses keep attribute docstrings instead, [] "
            "for none; a base listed only there does not keep the class "
            "docstring. allow exempts a more specific package. Module docstrings "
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
            "that read docstrings at runtime in style.docstring_readers, and the "
            "bases that read attribute docstrings in "
            "style.attribute_docstring_readers when they differ. No source is "
            "rewritten. Set style.docstrings to interfaces or forbid, or the "
            "option in a package override, to enable the rule."
        ),
        canonical="Write docstrings only on interfaces: Protocols and abstract methods",
        config=(
            "style.docstrings",
            "style.docstring_readers",
            "style.attribute_docstring_readers",
            "overrides",
        ),
        smell=(
            "A docstring paraphrases the name and signature it sits on and drifts "
            "from the code, and an attribute docstring is a comment Python "
            "discards."
        ),
        no_smell=(
            "Under docstrings: interfaces the contracts of Protocols and abstract "
            "methods keep their docstrings. A docstring that code reads at runtime "
            "stays by listing its decorator or base class in "
            "style.docstring_readers; style.attribute_docstring_readers decides "
            "separately which bases keep attribute docstrings."
        ),
        repair=(
            "Move what the docstring says into names, types and tests and delete "
            "it, or list the decorator or base class that reads it in "
            "style.docstring_readers, or the base that reads attribute "
            "docstrings in style.attribute_docstring_readers."
        ),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        contract = ctx.contracts.policy_for(target.module, "docstrings")
        mode = contract.spec.docstrings if contract else None
        if mode == "forbid":
            instruction = (
                "Write no class or function docstrings; say it in names, types and"
                " tests"
            )
        elif mode == "interfaces":
            instruction = (
                "Write docstrings only on Protocols with their members and on"
                " abstract classes with their abstract methods; say the rest in"
                " names, types and tests"
            )
        else:
            return None
        read = _read_at_runtime(ctx, target.module)
        return (
            f"{instruction}; docstrings read at runtime stay: {read}"
            if read
            else instruction
        )


def _read_at_runtime(ctx: AnalysisContext, module: str) -> str | None:
    """The docstrings the configured readers keep, as one phrase."""
    readers = ctx.contracts.policy_for(module, "docstring_readers")
    names = (readers.spec.docstring_readers if readers else None) or []
    attributes = ctx.contracts.policy_for(module, "attribute_docstring_readers")
    bases = attributes.spec.attribute_docstring_readers if attributes else None
    kept = []
    if names:
        listed = readable_list(names, conjunction="or")
        fields = (
            ", with the attribute docstrings of such a class" if bases is None else ""
        )
        kept.append(
            "the docstring of a class deriving from or a function decorated with"
            f" {listed}{fields}"
        )
    if bases:
        listed = readable_list(bases, conjunction="or")
        kept.append(f"the attribute docstrings of a class deriving from {listed}")
    return " and ".join(kept) or None
