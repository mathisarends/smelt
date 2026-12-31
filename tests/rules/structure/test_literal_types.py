from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import check, comparison_keys, introduced, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=("typing/duplicate-literal-type",))
SOURCE = """from typing import Literal
def first(button: Literal["left", "right"]): pass
def second(button: Literal["right", "left"]): pass
"""


def _project(tmp_path: Path, source: str = SOURCE, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/pointer.py": source,
        },
    )


def test_groups_the_pasted_pattern_without_losing_field_metadata(
    tmp_path: Path,
) -> None:
    source = """from typing import Annotated, Literal
from pydantic import Field
type ClickCount = Annotated[Literal[1, 2], Field(description="count")]
type ClickButton = Annotated[Literal["left", "right"], Field(description="button")]
def message(count: Literal[1, 2], button: Literal["left", "right"]) -> str:
    return button
"""
    root = _project(tmp_path, source)
    before = (root / "app/pointer.py").read_bytes()

    found = violations(root, OPTIONS)

    assert len(found) == 2
    assert {v.expected["literal"] for v in found if v.expected} == {
        "Literal[1, 2]",
        "Literal['left', 'right']",
    }
    assert [(v.line, v.column) for v in found] == [(3, 29), (4, 30)]
    for finding in found:
        assert finding.expected is not None
        assert finding.expected["count"] == 2
        assert finding.expected["automatic_rewrite"] is False
        assert len(finding.expected["literal_edges"]) == 2
    assert (root / "app/pointer.py").read_bytes() == before


@pytest.mark.parametrize(
    ("imports", "annotation"),
    [
        ("from typing import Literal as L", "L[1, 2]"),
        ("import typing as t", "t.Literal[1, 2]"),
        ("from typing_extensions import Literal", "Literal[1, 2]"),
        ("from typing import Literal", '"Literal[1, 2]"'),
        ("from typing import Literal, Annotated", 'Annotated[Literal[1, 2], "meta"]'),
        ("from typing import Literal, Required", "Required[Literal[1, 2]]"),
        ("from typing import Literal", "list[Literal[1, 2]] | None"),
        ("from typing import Literal", "Literal[Literal[1], 2]"),
        ("from typing import Literal", "Literal[2, 1, 2]"),
        ("from typing import Literal", "Literal[-1, +2]"),
    ],
)
def test_supported_annotations(tmp_path: Path, imports: str, annotation: str) -> None:
    root = _project(tmp_path, f"{imports}\na: {annotation}\nb: {annotation}\n")

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["count"] == 2
    assert finding.line == 2


@pytest.mark.parametrize(
    "alias",
    [
        "type Button = Literal[1, 2]",
        "Button: TypeAlias = Literal[1, 2]",
        "Button = Literal[1, 2]",
    ],
)
def test_alias_definitions_count_but_alias_uses_do_not(
    tmp_path: Path, alias: str
) -> None:
    root = _project(
        tmp_path,
        f"from typing import Literal, TypeAlias\n{alias}\n"
        "def first(x: Button): pass\ndef second(x: Button): pass\n",
    )
    assert not violations(root, OPTIONS)
    write_project(
        root, {"app/other.py": "from typing import Literal\nx: Literal[1, 2]\n"}
    )

    found = violations(root, OPTIONS)

    assert len(found) == 2
    assert {v.expected["count"] for v in found if v.expected} == {2}


@pytest.mark.parametrize(
    "source",
    [
        "from typing import Literal\na: Literal[1]\nb: Literal[1]",
        "from typing import Literal\na: Literal[0, 1]\nb: Literal[False, True]",
        "from typing import Literal, Annotated\na: Annotated[int, Literal[1, 2]]\nb: Annotated[int, Literal[1, 2]]",
        "from typing import Literal\na: Literal[Enum.A, Enum.B]\nb: Literal[Enum.A, Enum.B]",
        "from other import Literal\na: Literal[1, 2]\nb: Literal[1, 2]",
        "from .typing import Literal\na: Literal[1, 2]\nb: Literal[1, 2]",
        "from typing import Literal\nLiteral = object\na: Literal[1, 2]\nb: Literal[1, 2]",
        "from typing import Literal\ndef f(Literal): pass\na: Literal[1, 2]\nb: Literal[1, 2]",
        "import typing as t\nt.Literal = other\na: t.Literal[1, 2]\nb: t.Literal[1, 2]",
        "from typing import Literal\nfrom other import *\na: Literal[1, 2]\nb: Literal[1, 2]",
        'from typing import Literal\na: "not valid Python!"',
    ],
)
def test_nearby_valid_or_uncertain_cases(tmp_path: Path, source: str) -> None:
    assert not violations(_project(tmp_path, source), OPTIONS)


def test_does_not_group_separate_roots_or_test_files(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from typing import Literal\nx: Literal[1, 2]\n",
        "version: 5\nproject: {root_packages: [app, other]}\n",
    )
    write_project(
        root,
        {
            "other/__init__.py": "",
            "other/pointer.py": "from typing import Literal\nx: Literal[1, 2]\n",
            "tests/test_pointer.py": SOURCE,
        },
    )
    assert not violations(root, OPTIONS)


def test_opt_in_package_overrides_and_suppressions(tmp_path: Path) -> None:
    root = _project(tmp_path)
    assert not violations(root)
    assert (
        len(violations(root, CheckOptions(select=("typing/duplicate-literal-type",))))
        == 1
    )
    config = CONFIG + "rules: {typing/duplicate-literal-type: on}\n"
    (root / "smelt.yml").write_text(config, encoding="utf-8")
    assert len(violations(root)) == 1
    (root / "smelt.yml").write_text(
        config + "overrides:\n"
        "    local: {match: app, rules: {typing/duplicate-literal-type: off}}\n",
        encoding="utf-8",
    )
    assert not violations(root, OPTIONS)
    (root / "smelt.yml").write_text(config, encoding="utf-8")
    (root / "app/pointer.py").write_text(
        SOURCE.replace(
            'def first(button: Literal["left", "right"]): pass',
            'def first(button: Literal["left", "right"]): pass  # smelt: ignore[typing/duplicate-literal-type] -- Separate external contracts.',
        ),
        encoding="utf-8",
    )
    assert not violations(root)


def test_comparison_detects_growth_and_replacement_inside_an_existing_group(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, config=CONFIG)
    outcome = check(root, OPTIONS)
    baseline = comparison_keys(
        outcome.report.violations, snippet_reader(outcome.context)
    )
    assert not introduced(baseline, check(root, OPTIONS))
    (root / "app/pointer.py").write_text("\n\n" + SOURCE, encoding="utf-8")
    assert not introduced(baseline, check(root, OPTIONS))
    for changed in (
        SOURCE + 'def third(button: Literal["left", "right"]): pass\n',
        SOURCE.replace("def second", "def replacement"),
    ):
        (root / "app/pointer.py").write_text(changed, encoding="utf-8")
        assert len(introduced(baseline, check(root, OPTIONS))) == 1
    (root / "app/pointer.py").write_text(
        SOURCE.split("def second", maxsplit=1)[0], encoding="utf-8"
    )
    assert not introduced(baseline, check(root, OPTIONS))


def test_related_locations_are_bounded_for_large_groups(tmp_path: Path) -> None:
    source = "from typing import Literal\n" + "\n".join(
        f"def operation_{index}(button: Literal[1, 2]): pass" for index in range(20)
    )
    [finding] = violations(_project(tmp_path, source), OPTIONS)
    assert finding.expected is not None
    assert finding.expected["count"] == 20
    assert len(finding.expected["locations"]) == 5
    assert finding.expected["locations_truncated"] is True


ENUM_OPTIONS = CheckOptions(select=("typing/literal-duplicates-enum",))
SIDES = """
    from enum import StrEnum, auto


    class OrderSide(StrEnum):
        BUY = "buy"
        SELL = OFFER = auto()
        ASK = SELL
    """


def _trading(tmp_path: Path, orders: str, sides: str = SIDES) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/sides.py": sides,
            "app/orders.py": orders,
        },
    )


def test_reports_a_literal_that_repeats_the_values_of_a_string_enum(
    tmp_path: Path,
) -> None:
    root = _trading(
        tmp_path,
        """
        from typing import Literal

        type Side = Literal["sell", "buy"]


        def fee(side: Literal["buy", "sell"], venue: Literal["xetra", "nyse"]) -> int:
            return 1
        """,
    )

    [finding] = violations(root, ENUM_OPTIONS)

    assert finding.code == "typing/literal-duplicates-enum"
    assert finding.path == "app/orders.py"
    assert (finding.line, finding.column) == (3, 13)
    assert finding.message == (
        "Literal['buy', 'sell'] repeats the values of StrEnum OrderSide"
    )
    assert finding.expected == {
        "literal": "Literal['buy', 'sell']",
        "enum": "OrderSide",
        "enums": [{"name": "app.sides.OrderSide", "path": "app/sides.py", "line": 4}],
        "lines": [3, 6],
        "automatic_rewrite": False,
    }


def test_lists_every_enum_with_the_same_values_and_reports_each_file(
    tmp_path: Path,
) -> None:
    root = _trading(
        tmp_path,
        """
        import enum
        from typing import Literal


        class Direction(enum.StrEnum):
            SELL = "sell"
            BUY = "buy"


        def turn(direction: Literal["buy", "sell"]) -> None: ...
        """,
    )
    write_project(
        root,
        {"app/fees.py": 'import typing\nside: typing.Literal["buy", "sell"]\n'},
    )

    found = violations(root, ENUM_OPTIONS)

    assert [(item.path, item.line) for item in found] == [
        ("app/fees.py", 2),
        ("app/orders.py", 10),
    ]
    for finding in found:
        assert finding.expected is not None
        assert [item["name"] for item in finding.expected["enums"]] == [
            "app.orders.Direction",
            "app.sides.OrderSide",
        ]


@pytest.mark.parametrize(
    "orders",
    [
        'from typing import Literal\nside: Literal["buy"]\n',
        'from typing import Literal\nside: Literal["buy", "sell", "hold"]\n',
        "from typing import Literal\nfrom app.sides import OrderSide\n"
        "side: Literal[OrderSide.BUY, OrderSide.SELL]\n",
        'from typing import Literal\nside: Literal[b"buy", b"sell"]\n',
        'side = ["buy", "sell"]\n',
    ],
)
def test_keeps_literals_with_other_value_sets(tmp_path: Path, orders: str) -> None:
    assert not violations(_trading(tmp_path, orders), ENUM_OPTIONS)


@pytest.mark.parametrize(
    "sides",
    [
        pytest.param(
            'from enum import Enum\nclass OrderSide(Enum):\n    BUY = "buy"\n    SELL = "sell"\n',
            id="plain-enum",
        ),
        pytest.param(
            'class OrderSide:\n    BUY = "buy"\n    SELL = "sell"\n', id="plain-class"
        ),
        pytest.param(
            'from enum import StrEnum\nclass OrderSide(StrEnum):\n    BUY = "buy"\n',
            id="missing-member",
        ),
        pytest.param(
            "from enum import StrEnum\nclass OrderSide(StrEnum):\n"
            '    BUY = "buy"\n    SELL = "sell"\n    HOLD = label()\n',
            id="computed-value",
        ),
        pytest.param(
            "from enum import StrEnum, auto\nclass OrderSide(StrEnum):\n"
            "    def _generate_next_value_(name, start, count, last_values):\n"
            "        return name.upper()\n"
            "    BUY = auto()\n    SELL = auto()\n",
            id="custom-auto",
        ),
    ],
)
def test_keeps_literals_without_a_matching_string_enum(
    tmp_path: Path, sides: str
) -> None:
    orders = 'from typing import Literal\nside: Literal["buy", "sell"]\n'
    assert not violations(_trading(tmp_path, orders, sides), ENUM_OPTIONS)


def test_ignores_enums_of_another_root_package_and_test_files(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app, other]}\n",
            "app/__init__.py": "",
            "app/sides.py": SIDES,
            "other/__init__.py": "",
            "other/orders.py": 'from typing import Literal\nside: Literal["buy", "sell"]\n',
            "tests/test_orders.py": 'from typing import Literal\nside: Literal["buy", "sell"]\n',
        },
    )
    assert not violations(root, ENUM_OPTIONS)


def test_enum_literal_review_is_opt_in_and_suppressible(tmp_path: Path) -> None:
    orders = 'from typing import Literal\nside: Literal["buy", "sell"]\n'
    root = _trading(tmp_path, orders)
    assert not violations(root)
    config = CONFIG + "rules: {typing/literal-duplicates-enum: on}\n"
    (root / "smelt.yml").write_text(config, encoding="utf-8")
    assert len(violations(root)) == 1
    (root / "app/orders.py").write_text(
        "from typing import Literal\n"
        'side: Literal["buy", "sell"]  # smelt: ignore[typing/literal-duplicates-enum] -- Wire contract of the venue.\n',
        encoding="utf-8",
    )
    assert not violations(root)


def test_filters_matching_enums_by_the_importers_layer(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "architecture:\n  layer_root: app\n  layers: {domain: [], ui: [domain]}\n",
            "app/__init__.py": "",
            "app/ui/__init__.py": SIDES,
            "app/domain/__init__.py": "",
            "app/domain/cost.py": 'from typing import Literal\nSide = Literal["buy", "sell"]\n',
        },
    )
    options = CheckOptions(select=("typing/literal-duplicates-enum",))
    assert violations(root, options) == []
    write_project(root, {"app/domain/sides.py": SIDES})
    [item] = violations(root, options)
    assert item.expected is not None
    assert [entry["name"] for entry in item.expected["enums"]] == [
        "app.domain.sides.OrderSide"
    ]


def test_prefer_an_existing_enum_to_a_second_alias_for_the_same_values(
    tmp_path: Path,
) -> None:
    root = _trading(
        tmp_path,
        (
            "from typing import Literal\n"
            "Side = Literal['buy', 'sell']\n"
            "Other = Literal['sell', 'buy']\n"
            "Mode = Literal['open', 'closed']\n"
            "OtherMode = Literal['closed', 'open']\n"
        ),
    )
    options = CheckOptions(
        select=("typing/literal-duplicates-enum", "typing/duplicate-literal-type")
    )
    found = violations(root, options)
    assert [(v.code, v.line) for v in found] == [
        ("typing/literal-duplicates-enum", 2),
        ("typing/duplicate-literal-type", 4),
    ]
    assert (
        len(violations(root, CheckOptions(select=("typing/duplicate-literal-type",))))
        == 2
    )
