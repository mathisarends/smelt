from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project


def test_fixed_key_returns_keep_named_types_and_wire_formats_quiet(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                rules: {modeling/anonymous-dict-return: on}
                overrides:
                  wire: {match: app.wire, rules: {modeling/anonymous-dict-return: off}}
                """,
            "app/__init__.py": "",
            "app/records.py": """\
                from typing import TypedDict, override as replaces

                class Totals(TypedDict):
                    orders: int
                    units: int
                    cents: int

                def totals() -> dict[str, int]:
                    return {"orders": 3, "units": 4, "cents": 1500}

                def named() -> Totals:
                    return {"orders": 3, "units": 4, "cents": 1500}

                def by_id(rows):
                    return {row.id: row for row in rows}

                def to_dict():
                    return {"orders": 3, "units": 4, "cents": 1500}

                def merged(extra):
                    return {"orders": 3, "units": 4, "cents": 1500, **extra}

                class Handler:
                    @replaces
                    def fields(self) -> dict[str, int]:
                        return {"orders": 3, "units": 4, "cents": 1500}
                """,
            "app/wire/__init__.py": "def payload(): return {'a': 1, 'b': 2, 'c': 3}\n",
        },
    )
    found = violations(root, CheckOptions(select=("modeling/anonymous-dict-return",)))
    assert codes_at(found) == [("modeling/anonymous-dict-return", "app/records.py", 9)]
    assert found[0].expected == {
        "keys": ["cents", "orders", "units"],
        "count": 3,
        "min_keys": 3,
    }


def test_fixed_key_threshold_counts_distinct_keys(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
            "rules: {modeling/anonymous-dict-return: {state: on, min_keys: 2}}\n",
            "app/__init__.py": "def record(): return {'a': 1, 'b': 2}\ndef duplicate(): return {'a': 1, 'a': 2}\n",
        },
    )
    assert codes_at(
        violations(root, CheckOptions(select=("modeling/anonymous-dict-return",)))
    ) == [("modeling/anonymous-dict-return", "app/__init__.py", 1)]


def test_local_record_points_to_literal_even_after_consumer_call(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {modeling/anonymous-dict-return: {min_keys: 2}}\n",
            "app/__init__.py": """\
                from collections.abc import Mapping as Fields

                async def create(key, name) -> Fields[str, object]:
                    user: dict[str, object] = {"id": key, "name": name}
                    await save_user(user)
                    return user

                def nested(flag):
                    if flag:
                        totals = {"units": 2, "cents": 10}
                        return totals
                    return {}
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        ("modeling/anonymous-dict-return", "app/__init__.py", 4),
        ("modeling/anonymous-dict-return", "app/__init__.py", 10),
    ]
    assert found[0].expected == {"keys": ["id", "name"], "count": 2, "min_keys": 2}


def test_local_lookup_stops_at_mutation_rebinding_or_another_scope(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                def typed():
                    user: User = {"id": 1, "name": "Jo", "active": True}
                    return user

                def to_json():
                    return {"id": 1, "name": "Jo", "active": True}

                def changed(other):
                    payload = {"id": 1, "name": "Jo", "active": True}
                    payload.update(other)
                    return payload

                def dynamic(key):
                    payload = {"id": 1, "name": "Jo", "active": True}
                    payload[key] = 4
                    return payload

                def replaced(other):
                    payload = {"id": 1, "name": "Jo", "active": True}
                    payload = other
                    return payload

                def outer():
                    payload = {"id": 1, "name": "Jo", "active": True}
                    def inner():
                        return payload
                    return inner
                """,
        },
    )
    assert (
        violations(root, CheckOptions(select=("modeling/anonymous-dict-return",))) == []
    )


def test_output_record_repair_also_satisfies_pydantic_policy(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/records.py": """
                from pydantic import BaseModel

                class Product(BaseModel):
                    title: str
                    price: float
                    stock: int

                def fields(product: Product) -> dict[str, str | float]:
                    return {"title": product.title, "price": product.price, "stock": product.stock}
            """,
        },
    )
    options = CheckOptions(
        select=("modeling/anonymous-dict-return", "pydantic/prefer-model")
    )
    [finding] = violations(root, options)
    assert finding.hint is not None
    assert "model_dump" in finding.hint
    assert "TypedDict" not in finding.hint

    path = root / "app/records.py"
    source = path.read_text(encoding="utf-8")
    repaired = source.replace(
        '{"title": product.title, "price": product.price, "stock": product.stock}',
        'product.model_dump(include={"title", "price", "stock"})',
    )
    path.write_text(repaired, encoding="utf-8")
    assert violations(root, options) == []


def test_open_mapping_keeps_fixed_keys_visible_across_modules(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "from .types import Document\n",
            "app/types.py": """\
                from typing import Any
                # smelt: open-mapping -- Documents may include extensions
                type Document = dict[str, Any]
                """,
            "app/read.py": """\
                from app import Document as Node
                type Result = Node | None
                def one() -> Node:
                    return {"id": 1, "name": "Jo", "active": True}
                def two() -> Result:
                    row: Node = {"id": 1, "name": "Jo", "active": True}
                    return row
                def dynamic(key) -> Node:
                    return {key: 1, "name": "Jo", "active": True}
                """,
        },
    )
    rule = "modeling/anonymous-dict-return"
    assert codes_at(violations(root, CheckOptions(select=(rule,)))) == [
        (rule, "app/read.py", 4),
        (rule, "app/read.py", 6),
    ]
