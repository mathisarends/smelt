from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class MutableFieldInFrozenDataclass(Rule):
    name = "modeling/mutable-field-in-frozen-dataclass"
    code = name
    category = Category.MODELING
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A frozen dataclass directly declares a mutable collection field.",
        rationale=(
            "frozen=True prevents rebinding fields, but list, dict and set contents "
            "can still change, including through a reference passed to the "
            "constructor. On a dataclass explicitly decorated with frozen=True, "
            "Smelt reports a built-in dict, list or set as the field type or a "
            "member of X | Y, Optional[X] or Union[X, Y]. Each field is reported "
            "once, naming the first mutable member. Smelt resolves module/import "
            "aliases and quoted annotations, conservatively skipping names bound "
            "again anywhere in the file, local imports and wildcard imports. "
            "ClassVar, InitVar, inherited fields, collections inside other types, "
            "user-defined types and type aliases are outside its scope. Non-frozen "
            "classes and tests are ignored. A Mapping annotation is a read-only "
            "interface, not proof of runtime or deep immutability. Intentional "
            "mutable reference holders can keep a reasoned field suppression."
        ),
        bad=(
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            "class Arguments:\n"
            "    names: dict[str, str]"
        ),
        good=(
            "from collections.abc import Mapping\n"
            "from dataclasses import dataclass\n"
            "from types import MappingProxyType\n\n"
            "@dataclass(frozen=True)\n"
            "class Arguments:\n"
            "    names: Mapping[str, str]\n\n"
            "    def __post_init__(self) -> None:\n"
            '        object.__setattr__(self, "names", MappingProxyType(dict(self.names)))'
        ),
        fix=(
            "Review ownership. Use tuple or frozenset for immutable sequences/sets. "
            "For a mapping, copy before wrapping it in MappingProxyType: wrapping "
            "the caller's original dict alone still reflects alias mutations. "
            "Changing only the annotation to Mapping freezes nothing. Copying or "
            "freezing may change behavior, so no automatic rewrite is performed. "
            "Enable rules: {modeling/mutable-field-in-frozen-dataclass: warning}, or select modeling/mutable-field-in-frozen-dataclass."
        ),
        canonical=(
            "Use tuple, frozenset or a read-only mapping for fields of frozen"
            " dataclasses"
        ),
        config=("rules", "overrides"),
    )
