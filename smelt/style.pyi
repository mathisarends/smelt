"""Static rules about how code reads, wherever it lives.

Import these names when the repair rewrites the code in place.
Smelt reads the declarations and never imports the file.
"""

from .declarations import (
    Handlers as Handlers,
    Names,
    PackSelector,
    Required,
    RulePack as RulePack,
    Scoped,
    Words,
    forbid as forbid,
    require as require,
)

class _Calls:
    def to(self, target: str, /) -> Scoped: ...

class _Method:
    def is_async(self) -> Required: ...

class _Class(Scoped):
    def method(self, name: str, /) -> _Method: ...

class _Classes:
    def named(self, name: str, /, *others: str) -> _Class: ...
    def name_ends_with(self, suffix: str, /, *others: str) -> _Class: ...

class _UniqueInstance:
    def named(self, name: str, /) -> Required: ...

class _Instance:
    def in_package(self, name: str, /) -> _Instance: ...
    def not_in_package(self, name: str, /, *others: str) -> _Instance: ...
    def in_layer(self, name: str, /) -> _Instance: ...
    def when_unique(self) -> _UniqueInstance: ...

class _Instances:
    def of(self, constructor: str, /) -> _Instance: ...

calls: _Calls
classes: _Classes
comments: Words
identifiers: Words
instances: _Instances
modules: Words
strings: Words

class Keyword:
    def __init__(self, *, name: str, hint: str, allow_none: bool = ...) -> None: ...

class ResponseKeywords:
    def __init__(
        self,
        *,
        skip_constructor: Names,
        skip_decorator: Names,
        model: str,
        status: str,
        contract: str,
        contract_status: str,
        contract_metadata: Names,
    ) -> None: ...

def instance_name(
    *,
    constructors: Names,
    name: str,
    decorates: bool = ...,
    prefix_only: bool = ...,
) -> PackSelector: ...
def decorator_keywords(
    *,
    constructors: Names,
    methods: Names,
    enabled_by: str,
    required: tuple[Keyword, ...] | list[Keyword],
) -> PackSelector: ...
def redundant_response(
    *,
    constructors: Names,
    methods: Names,
    responses: Names,
    contracts: Names,
    status: int,
    constants: Names,
    replacement: str,
    handler: str,
    keywords: ResponseKeywords,
) -> PackSelector: ...
def forwarding_factory(
    *,
    base: str,
    decorator: str,
    options: Names,
    result_keyword: str,
) -> PackSelector: ...
