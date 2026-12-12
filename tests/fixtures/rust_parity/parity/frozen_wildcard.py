"""modeling/mutable-field-in-frozen-dataclass and complexity/inline-constructor-receiver skip files with wildcard imports."""

from dataclasses import dataclass
from os.path import *


@dataclass(frozen=True)
class Unknown:
    values: list[int]


class Local:
    def run(self):
        return self


result = Local().run()
