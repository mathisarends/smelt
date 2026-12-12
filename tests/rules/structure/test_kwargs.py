from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project


def test_open_signatures_include_consumers_that_also_forward_keywords(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject: {root_packages: [app]}\nrules: {typing/implicit-keyword-contract: warning}\n",
            "app/__init__.py": """\
                from typing import Any as Anything

                def create(**fields):
                    return fields["name"]

                async def wrapper(**options: Anything):
                    options.pop("trace", None)
                    return await send(**options)

                class Service:
                    @classmethod
                    def parse(cls, **values: object):
                        return values
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        ("typing/implicit-keyword-contract", "app/__init__.py", 3),
        ("typing/implicit-keyword-contract", "app/__init__.py", 6),
        ("typing/implicit-keyword-contract", "app/__init__.py", 12),
    ]
    assert found[1].expected == {
        "function": "wrapper",
        "parameter": "options",
        "kind": "Any",
    }


def test_forwarders_typed_keywords_and_external_signatures_stay_quiet(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import Any, Unpack

                async def forward(*args, **kwargs: Any):
                    return await send(*args, **kwargs)

                def options(**fields: Unpack[Options]):
                    return fields

                def decorate(*args: P.args, **kwargs: P.kwargs):
                    return kwargs

                def labels(**values: str):
                    return values

                def abstract(**values): ...

                class Child(Parent):
                    @override
                    def callback(self, **fields):
                        return fields

                    def __init__(self, **fields):
                        self.fields = fields
                """,
        },
    )
    assert (
        violations(root, CheckOptions(select=("typing/implicit-keyword-contract",)))
        == []
    )
