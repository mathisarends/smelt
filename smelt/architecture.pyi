"""Static rules about where code lives and who may depend on whom.

Import these names when the repair moves code or changes a dependency.
Smelt reads the declarations and never imports the file.
"""

from typing import Self

from .declarations import (
    Forbidden,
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

class _Call(Scoped):
    def only_in_modules(self, pattern: str, /, *others: str) -> Required: ...

class _Calls:
    def to(self, target: str, /) -> _Call: ...

class _Imports:
    def from_package(self, name: str, /) -> Self: ...
    def not_from_package(self, name: str, /, *others: str) -> Self: ...
    def from_layer(self, name: str, /) -> Self: ...
    def to_package(self, name: str, /) -> _TargetedImports: ...
    def to_layer(self, name: str, /) -> _TargetedImports: ...
    def cross_feature(self) -> _TargetedImports: ...

class _TargetedImports(_Imports, Forbidden):
    def through(self, entry: str, /, *others: str) -> Required: ...

calls: _Calls
identifiers: Words
imports: _Imports
modules: Words
strings: Words

def separate_declarations(
    *,
    constructors: Names,
    description: str,
    bases: Names,
    class_kind: str,
    class_file: str,
    factories: Names,
    value_kind: str,
    value_file: str,
) -> PackSelector: ...
