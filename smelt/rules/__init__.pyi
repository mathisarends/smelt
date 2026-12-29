"""Static declarations for local rules and distributable packs. Smelt never imports these files."""

from typing import Self, TypedDict, Unpack

class _Scoped:
    def in_layer(self, name: str, /) -> Self: ...
    def in_member(self, path: str, /) -> Self: ...
    def in_package(self, name: str, /) -> Self: ...
    def excluding_package(self, name: str, /, *others: str) -> Self: ...

class _Forbidden(_Scoped): ...
class _Required: ...

class _Words:
    def containing_words(self, word: str, /, *others: str) -> _Forbidden: ...

class _Call(_Forbidden):
    def only_in_modules(self, pattern: str, /, *others: str) -> _Required: ...

class _UniqueInstance:
    def named(self, name: str, /) -> _Required: ...

class _Instance(_Scoped):
    def when_unique(self) -> _UniqueInstance: ...

class _Instances:
    def of(self, constructor: str, /) -> _Instance: ...

class _Calls:
    def to(self, target: str, /) -> _Call: ...

class _Imports(_Forbidden):
    def from_package(self, name: str, /) -> Self: ...
    def from_layer(self, name: str, /) -> Self: ...
    def to_package(self, name: str, /) -> Self: ...
    def to_layer(self, name: str, /) -> Self: ...
    def cross_feature(self) -> Self: ...
    def through(self, entry: str, /, *others: str) -> _Required: ...

class _Method:
    def is_async(self) -> _Required: ...

class _Class(_Forbidden):
    def method(self, name: str, /) -> _Method: ...

class _Classes:
    def named(self, name: str, /, *others: str) -> _Class: ...
    def name_ends_with(self, suffix: str, /, *others: str) -> _Class: ...

class _Package(_Scoped):
    def files(self, name: str, /, *others: str) -> _Required: ...

class _Packages:
    def in_layer(self, name: str, /) -> _Package: ...
    def in_member(self, path: str, /) -> _Package: ...
    def in_package(self, name: str, /) -> _Package: ...

comments: _Words
identifiers: _Words
modules: _Words
strings: _Words
classes: _Classes
calls: _Calls
instances: _Instances
imports: _Imports
packages: _Packages

def forbid(code: str, selector: _Forbidden, /, *, hint: str) -> None: ...
def require(code: str, selector: _Required, /, *, hint: str) -> None: ...

type _Names = tuple[str, ...] | list[str]

class Handlers:
    def __init__(self, *, constructors: _Names, methods: _Names) -> None: ...

class Keyword:
    def __init__(self, *, name: str, hint: str, allow_none: bool = ...) -> None: ...

class ResponseKeywords:
    def __init__(
        self,
        *,
        skip_constructor: _Names,
        skip_decorator: _Names,
        model: str,
        status: str,
        contract: str,
        contract_status: str,
        contract_metadata: _Names,
    ) -> None: ...

class _PackSelector: ...

def instance_name(
    *,
    constructors: _Names,
    name: str,
    decorates: bool = ...,
    prefix_only: bool = ...,
) -> _PackSelector: ...
def decorator_keywords(
    *,
    constructors: _Names,
    methods: _Names,
    enabled_by: str,
    required: tuple[Keyword, ...] | list[Keyword],
) -> _PackSelector: ...
def separate_declarations(
    *,
    constructors: _Names,
    description: str,
    bases: _Names,
    class_kind: str,
    class_file: str,
    factories: _Names,
    value_kind: str,
    value_file: str,
) -> _PackSelector: ...
def redundant_response(
    *,
    constructors: _Names,
    methods: _Names,
    responses: _Names,
    contracts: _Names,
    status: int,
    constants: _Names,
    replacement: str,
    handler: str,
    keywords: ResponseKeywords,
) -> _PackSelector: ...
def forwarding_factory(
    *,
    base: str,
    decorator: str,
    options: _Names,
    result_keyword: str,
) -> _PackSelector: ...

class _RuleOptions(TypedDict, total=False):
    imports: _Names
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
    """Static input to smelt extensions build."""

    def __init__(
        self,
        namespace: str,
        /,
        *,
        handlers: Handlers = ...,
        annotation_wrappers: _Names = ...,
        wiring_bases: _Names = ...,
    ) -> None: ...
    def require(
        self,
        name: str,
        selector: _Required | _PackSelector,
        /,
        *,
        hint: str,
        **options: Unpack[_RuleOptions],
    ) -> None: ...
    def forbid(
        self,
        name: str,
        selector: _Forbidden,
        /,
        *,
        hint: str,
        **options: Unpack[_RuleOptions],
    ) -> None: ...
