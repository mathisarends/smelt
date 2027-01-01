"""What smelt.style and smelt.architecture share. Rule files import from those two."""

from typing import Self, TypedDict, Unpack

class Forbidden: ...
class Required: ...

class Scoped(Forbidden):
    def in_package(self, name: str, /) -> Self: ...
    def not_in_package(self, name: str, /, *others: str) -> Self: ...
    def in_layer(self, name: str, /) -> Self: ...

class Words:
    def containing_words(self, word: str, /, *others: str) -> Scoped: ...

def forbid(name: str, selector: Forbidden, /, *, hint: str) -> None: ...
def require(name: str, selector: Required, /, *, hint: str) -> None: ...

type Names = tuple[str, ...] | list[str]

class PackSelector: ...

class Handlers:
    def __init__(self, *, constructors: Names, methods: Names) -> None: ...

class RuleOptions(TypedDict, total=False):
    imports: Names
    summary: str
    fix: str
    rationale: str
    bad: str
    good: str
    smell: str
    no_smell: str
    repair: str
    subject: str

class RulePack:
    """Static input to smelt extensions build. Its rules share the domain of the module."""

    def __init__(
        self,
        namespace: str,
        /,
        *,
        handlers: Handlers = ...,
        annotation_wrappers: Names = ...,
        wiring_bases: Names = ...,
    ) -> None: ...
    def require(
        self,
        name: str,
        selector: Required | PackSelector,
        /,
        *,
        hint: str,
        **options: Unpack[RuleOptions],
    ) -> None: ...
    def forbid(
        self,
        name: str,
        selector: Forbidden,
        /,
        *,
        hint: str,
        **options: Unpack[RuleOptions],
    ) -> None: ...
