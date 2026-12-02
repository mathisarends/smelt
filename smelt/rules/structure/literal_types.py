from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class DuplicateLiteralType(Rule):
    code = "TYP005"
    name = "typing/duplicate-literal-type"
    category = Category.TYPING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Review repeated multi-value Literal types for a shared type alias.",
        rationale="Repeated Literal value sets can drift when a contract changes. This opt-in review groups identical raw value sets within each analyzed root package, including repetitions across modules. It reports one finding per participating file and value set, with related source locations. Direct typing/typing_extensions imports, import aliases, quoted annotations, nested explicit Literals, type aliases and Annotated's first argument are supported. Annotated metadata is never compared or treated as a type. Order and repeated members do not matter; values retain their Python types. Singleton Literals, enum members, named-alias expansion, uncertain imports, test files and separate root packages are excluded. Same-valued types can represent unrelated concepts, so this is a review hint rather than proof that they should share a name. Package rule overrides and suppressions govern findings at each participating file; other analyzed source files still contribute evidence.",
        bad='from typing import Annotated, Literal\nfrom pydantic import Field\n\ntype ClickButton = Annotated[Literal["left", "right"], Field(description="Mouse button")]\n\ndef click_message(button: Literal["left", "right"]) -> str:\n    return button',
        good='from typing import Annotated, Literal\nfrom pydantic import Field\n\ntype MouseButton = Literal["left", "right"]\ntype ClickButton = Annotated[MouseButton, Field(description="Mouse button")]\n\ndef click_message(button: MouseButton) -> str:\n    return button',
        fix="Define or reuse a shared plain type alias when the occurrences describe the same concept. Keep Field descriptions and constraints on the Annotated wrappers that need them. Choose an owning module that respects architecture boundaries and avoids import cycles. Review Python-version, runtime annotation and schema behavior before changing aliases; use TypeAlias syntax where the supported Python version requires it. Suppress intentional independent contracts with a reason. No automatic rewrite is performed; analyzed code is never executed.",
        canonical=(
            "Share one type alias for a repeated multi-value Literal that "
            "names one concept"
        ),
        config=("rules", "style.overrides"),
    )


class DuplicateEnumLiteral(Rule):
    code = "TYP010"
    name = "typing/duplicate-enum-literal"
    category = Category.TYPING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A multi-value Literal type repeats the values of a project StrEnum.",
        rationale="An enum and a Literal that list the same strings are two definitions of one value set. A value added to the enum is missing from the Literal until someone notices, and callers convert between the two with .value or raw strings. This opt-in hint compares each Literal of two or more strings with the member values of the StrEnum classes in the same root package and reports an exact match, once per file and value set. It recognizes uniquely bound top-level classes that inherit directly from enum.StrEnum, with string, standard auto() and member-alias values, and the Literal forms of typing/duplicate-literal-type. Classes with a custom _generate_next_value_ are excluded, as are subsets, single-value Literals, other enum types, test files and enums of another root package. Equal values can still name unrelated concepts, so every matching enum is listed for review.",
        bad='from enum import StrEnum\nfrom typing import Literal\n\nclass OrderSide(StrEnum):\n    BUY = "buy"\n    SELL = "sell"\n\ndef fee(side: Literal["buy", "sell"]) -> int:\n    return 1 if side == "buy" else 2',
        good='from enum import StrEnum\n\nclass OrderSide(StrEnum):\n    BUY = "buy"\n    SELL = "sell"\n\ndef fee(side: OrderSide) -> int:\n    return 1 if side is OrderSide.BUY else 2',
        fix="Annotate with the enum when both describe the same concept; validation frameworks such as Pydantic still accept the raw strings at the boundary. Use Literal[Enum.MEMBER] for a single variant. Keep the Literal where the enum cannot be imported without breaking a boundary, or where the values only coincide, and suppress that finding with the reason. No automatic rewrite is performed; analyzed code is never executed.",
        canonical="Annotate with the StrEnum instead of repeating its values in a Literal",
        config=("rules", "style.overrides"),
        smell="One value set has two definitions that can drift apart.",
        no_smell="Keep a Literal that only shares its spelling with the enum or must not import it; suppress it with that reason.",
        repair="Annotate with the listed enum, or with Literal[Enum.MEMBER] for one variant.",
        group_by=("enum",),
        subject="{literal} -> {enum}",
    )
