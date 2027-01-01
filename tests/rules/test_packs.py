from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.engine.check import CheckOptions
from tests.helpers import (
    add_sample_pack,
    codes_at,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_pack_selectors_use_the_declared_types_and_keywords(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/routes.py": """
                from sample import Router as Api, Record, Fault
                api = Api()
                class Job(Record): ...
                missing = Fault()
                @api.get()
                def start(): ...
                @api.get(label="stop")
                def stop(): ...
                @api.get(public=False)
                def internal(): ...
                @other.get()
                def unrelated(): ...
            """,
            "app/records.py": "from sample import Record\nclass Order(Record): ...\n",
            "app/wiring.py": """
                from sample import Wiring, supply
                class Service:
                    def __init__(self, names: list[str]): ...
                class Services(Wiring):
                    @supply(label="main")
                    def service(self, names: list[str]) -> Service:
                        return Service(names)
                    @supply(public=True)
                    def other(self, names: list[str]) -> Service:
                        return Service(names)
            """,
        },
    )
    add_sample_pack(root)
    assert violations(root) == []
    found = violations(root, CheckOptions(select=("sample",)))
    assert codes_at(found) == [
        ("sample/local-declaration", "app/routes.py", 3),
        ("sample/local-declaration", "app/routes.py", 4),
        ("sample/missing-label", "app/routes.py", 5),
        ("sample/redundant-supplier", "app/wiring.py", 6),
    ]
    assert found[-1].expected is not None
    assert found[-1].expected["suggested_registration"] == (
        "supply(Service, label='main', result=Service)"
    )
