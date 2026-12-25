from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from smelt.engine.fixes import apply_fixes
from tests.helpers import (
    assert_imports_sorted,
    check,
    codes_at,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path

_RULE = "pydantic/prefer-copy-replace"
_SELECTED = CheckOptions(select=(_RULE,))
_PROJECT = "version: 5\nproject:\n  root_packages: [app]\n"


def _project(root: Path, source: str, *, python: str | None = "3.13") -> Path:
    version = f'  python_version: "{python}"\n' if python else ""
    return write_project(
        root,
        {
            "smelt.yml": _PROJECT + version,
            "app/__init__.py": "",
            "app/order.py": source,
        },
    )


def _method(annotation: str, body: str) -> str:
    return (
        "import typing\n"
        "from typing import Optional, Self\n\n\n"
        "class Order(BaseModel):\n"
        f"    def with_title(self, title: str) -> {annotation}:\n"
        f"        {body}\n"
    )


def _fixed(root: Path) -> str:
    apply_fixes(check(root, _SELECTED), lambda: check(root, _SELECTED), unsafe=True)
    return (root / "app/order.py").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("call", "fields"),
    [
        ('order.model_copy(update={"title": title})', ["title"]),
        ('order.model_copy(update={"title": title, "total": 1})', ["title", "total"]),
        ('self.order.model_copy(update={"title": title})', ["title"]),
        ('(await load()).model_copy(update={"title": title})', ["title"]),
        ('orders[0].customer().model_copy(update={"title": title})', ["title"]),
    ],
)
def test_a_copy_with_literal_field_names_is_reported(
    tmp_path: Path, call: str, fields: list[str]
) -> None:
    root = _project(tmp_path, f"async def rename(title):\n    return {call}\n")

    assert violations(root) == []
    [finding] = violations(root, _SELECTED)

    assert codes_at([finding]) == [(_RULE, "app/order.py", 2)]
    assert finding.expected is not None
    assert finding.expected["fields"] == fields


@pytest.mark.parametrize(
    "call",
    [
        "order.model_copy()",
        "order.model_copy(update=changes)",
        "order.model_copy(update={})",
        'order.model_copy(update={"title": title}, deep=True)',
        'order.model_copy(update={"title": title, **changes})',
        'order.model_copy(update={"title": title, key: 1})',
        'order.model_copy(update={"class": title})',
        'order.model_copy(update={"line-item": title})',
        'order.model_copy(update={"title": title, "title": 1})',
        'super().model_copy(update={"title": title})',
        'order.copy(update={"title": title})',
        'model_copy(update={"title": title})',
        "copy.replace(order, title=title)",
    ],
)
def test_calls_without_an_equal_keyword_form_stay_quiet(
    tmp_path: Path, call: str
) -> None:
    root = _project(tmp_path, f"def rename(order, title):\n    return {call}\n")

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    ("annotation", "body"),
    [
        ("Self", "return {copy}"),
        ("Self | None", "return {copy}"),
        ("None | Self", "return {copy}"),
        ("Optional[Self]", "return {copy}"),
        ("'Self | None'", "return {copy}"),
        ("typing.Self", "return {copy}"),
        ("Self", "return {copy} if title else self"),
        ("Self", "return {copy}.checked()"),
        ("Self", "return (changed := {copy})"),
        ("Self", "changed = {copy}\n        return changed"),
        ("Self", "changed: Self = {copy}\n        return changed"),
        ("tuple[Self, Item]", "return {copy}, self.item"),
        ("list[Self]", "return [{copy}]"),
        ("Iterator[Self]", "yield {copy}"),
    ],
)
def test_a_copy_that_a_method_returns_as_self_stays_quiet(
    tmp_path: Path, annotation: str, body: str
) -> None:
    copied = body.format(copy='self.model_copy(update={"title": title})')
    root = _project(tmp_path, _method(annotation, copied))

    assert violations(root, _SELECTED) == []


def test_self_from_a_type_checking_import_counts(tmp_path: Path) -> None:
    source = _method("Self", 'return self.model_copy(update={"title": title})')
    root = _project(
        tmp_path,
        source.replace(
            "from typing import Optional, Self\n",
            "if typing.TYPE_CHECKING:\n    from typing_extensions import Self\n",
        ),
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "signature",
    [
        "def change[T: A](item: T) -> T:",
        "def change[T: (A, B)](item: T) -> T:",
        "def change[T: A](*, item: 'T') -> 'T | None':",
        "from typing import TypeVar\nT = TypeVar('T', bound=A)\n"
        "def change(item: T) -> T:",
        "import typing_extensions as te\nT = te.TypeVar('T', A, B)\n"
        "def change(item: T) -> te.Optional[T]:",
        "class Editor[T: A]:\n    def change(self, item: T) -> T:",
    ],
)
def test_a_copy_returned_as_its_type_parameter_stays_quiet(
    tmp_path: Path, signature: str
) -> None:
    root = _project(
        tmp_path,
        signature + '\n        return item.model_copy(update={"section": ""})\n',
    )

    assert violations(root, _SELECTED) == []


def test_only_the_copy_returned_as_its_type_parameter_is_protected(
    tmp_path: Path,
) -> None:
    source = (
        "import copy\n\n\n"
        "def change[T: A](item: T, other: A) -> tuple[T, A]:\n"
        '    send(item.model_copy(update={"section": "preview"}))\n'
        '    result = item.model_copy(update={"section": ""})\n'
        '    return result, other.model_copy(update={"section": "other"})\n'
    )
    root = _project(tmp_path, source)

    assert _fixed(root) == (
        "import copy\n\n\n"
        "def change[T: A](item: T, other: A) -> tuple[T, A]:\n"
        '    send(copy.replace(item, section="preview"))\n'
        '    result = item.model_copy(update={"section": ""})\n'
        '    return result, copy.replace(other, section="other")\n'
    )


@pytest.mark.parametrize(
    "signature",
    [
        "def change[T: A](item: T) -> A:",
        "def change(item: T) -> T:",
        "from app import TypeVar\nT = TypeVar('T')\ndef change(item: T) -> T:",
        "def change[T: A](item: A) -> T:",
    ],
)
def test_a_parameter_without_a_matching_type_variable_is_still_checked(
    tmp_path: Path, signature: str
) -> None:
    root = _project(
        tmp_path, signature + '\n    return item.model_copy(update={"section": ""})\n'
    )

    [finding] = violations(root, _SELECTED)

    assert finding.fix is not None


@pytest.mark.parametrize(
    ("annotation", "body", "fixed"),
    [
        (
            "Order",
            'return self.model_copy(update={"title": title})',
            "return copy.replace(self, title=title)",
        ),
        (
            "Self",
            'send(self.model_copy(update={"title": title}))\n        return self',
            "send(copy.replace(self, title=title))\n        return self",
        ),
        (
            "Self",
            'item = self.item.model_copy(update={"title": title})\n'
            "        return self.with_item(item)",
            "item = copy.replace(self.item, title=title)\n"
            "        return self.with_item(item)",
        ),
        (
            "tuple[Self, Item]",
            'return self, self.item.model_copy(update={"title": title})',
            "return self, copy.replace(self.item, title=title)",
        ),
    ],
)
def test_other_copies_in_a_method_are_still_rewritten(
    tmp_path: Path, annotation: str, body: str, fixed: str
) -> None:
    imports = "import copy\n"
    root = _project(tmp_path, imports + _method(annotation, body))

    assert _fixed(root) == imports + _method(annotation, fixed)


@pytest.mark.parametrize("python", ["3.12", None])
def test_the_rule_needs_a_minimum_with_copy_replace(
    tmp_path: Path, python: str | None
) -> None:
    root = _project(
        tmp_path, 'renamed = order.model_copy(update={"title": 1})\n', python=python
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            'order.model_copy(update={"title": title, "total": 1})',
            "copy.replace(order, title=title, total=1)",
        ),
        (
            '(await load()).model_copy(update={"title": title})',
            "copy.replace(await load(), title=title)",
        ),
        (
            'order.model_copy(update={"title": (yield), "total": lambda: 1},)',
            "copy.replace(order, title=(yield), total=lambda: 1)",
        ),
        (
            'order.model_copy(update=({"title" : title}))',
            "copy.replace(order, title=title)",
        ),
        (
            'order.model_copy(update={"line": line.model_copy(update={"total": 1})})',
            "copy.replace(order, line=copy.replace(line, total=1))",
        ),
    ],
)
def test_the_fix_passes_the_fields_as_keywords(
    tmp_path: Path, before: str, after: str
) -> None:
    root = _project(tmp_path, f"import copy\n\nrenamed = {before}\n")

    assert _fixed(root) == f"import copy\n\nrenamed = {after}\n"
    assert violations(root, _SELECTED) == []


def test_the_fix_keeps_comments_between_the_fields(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        import copy

        renamed = order.model_copy(
            update={
                # The customer sees this one.
                "title": title,  # not empty
                "total": 1,
            }
        )
        """,
    )

    fixed = _fixed(root)

    assert ast.dump(ast.parse(fixed)) == ast.dump(
        ast.parse("import copy\nrenamed = copy.replace(order, title=title, total=1)")
    )
    assert "# The customer sees this one." in fixed
    assert "title=title,  # not empty" in fixed


@pytest.mark.parametrize(
    "source",
    [
        'renamed = order.model_copy(  # keep\n    update={"title": 1}\n)\n',
        'copy = 1\nrenamed = order.model_copy(update={"title": 1})\n',
        'from orders import *\nrenamed = order.model_copy(update={"title": 1})\n',
        'def rename():\n    return (yield).model_copy(update={"title": 1})\n',
    ],
)
def test_a_copy_that_cannot_be_rewritten_safely_has_no_fix(
    tmp_path: Path, source: str
) -> None:
    root = _project(tmp_path, source)

    [finding] = violations(root, _SELECTED)

    assert finding.fix is None
    assert finding.expected is not None
    assert finding.expected["automatic_rewrite"] is False


@pytest.mark.parametrize(
    "member",
    [
        "def copy(self) -> Self:\n        return self",
        "copy: bool = False",
        "copy = None",
        "class copy: ...",
        "@property\n    def copy(self): ...\n    @copy.setter\n    def copy(self, value): ...",
    ],
)
@pytest.mark.parametrize("imports", ["", "import copy\n\n\n"])
def test_a_class_member_named_copy_does_not_hide_the_module(
    tmp_path: Path, member: str, imports: str
) -> None:
    source = (
        f"class Quarantine:\n    {member}\n\n"
        "    def change(self, item: Item, state: str) -> Item:\n"
        "        return {changed}\n\n\n"
        "def change(item: Item, state: str) -> Item:\n"
        "    return {changed}\n"
    )
    root = _project(
        tmp_path,
        imports
        + source.replace("{changed}", 'item.model_copy(update={"state": state})'),
    )

    assert _fixed(root) == "import copy\n\n\n" + source.replace(
        "{changed}", "copy.replace(item, state=state)"
    )


@pytest.mark.parametrize(
    "source",
    [
        "class Order:\n    copy = 1\n    changed = {copy}\n",
        "class Order:\n    def copy(self): ...\n    changed = {copy}\n",
        "class Order:\n    def copy(self): ...\n    def rename(self, item={copy}): ...\n",
        "class Order:\n    def copy(self): ...\n    @register({copy})\n    def rename(self): ...\n",
        "import copy\nclass Order:\n    copy = 1\n    changed = {copy}\n",
        "class Order:\n    global copy\n    def copy(self): ...\n    def rename(self):\n        return {copy}\n",
        "class Order:\n    def copy(self): ...\n    def rename(self, copy):\n        return {copy}\n",
        "class Order:\n    def copy(self): ...\n    def rename(self):\n        copy = 1\n        return {copy}\n",
        "def copy(): ...\nclass Order:\n    def copy(self): ...\n    def rename(self):\n        return {copy}\n",
    ],
)
def test_a_name_that_hides_the_module_at_the_call_prevents_the_fix(
    tmp_path: Path, source: str
) -> None:
    root = _project(
        tmp_path, source.replace("{copy}", 'item.model_copy(update={"title": 1})')
    )

    [finding] = violations(root, _SELECTED)

    assert finding.fix is None


def test_a_call_in_a_class_body_uses_a_name_that_the_class_leaves_visible(
    tmp_path: Path,
) -> None:
    call = 'item.model_copy(update={"title": 1})'
    root = _project(
        tmp_path,
        "from copy import replace\n\n\n"
        f"class Order:\n    replace = 1\n    changed = {call}\n",
    )

    assert _fixed(root) == (
        "import copy\nfrom copy import replace\n\n\n"
        "class Order:\n    replace = 1\n    changed = copy.replace(item, title=1)\n"
    )


def test_only_the_calls_in_the_class_body_itself_keep_the_old_form(
    tmp_path: Path,
) -> None:
    source = (
        "import copy\n\n\n"
        "class Order:\n"
        "    copy = 1\n"
        '    changed = item.model_copy(update={"title": 1})\n\n'
        "    class Line:\n"
        "        changed = {nested}\n\n"
        "    def rename(self):\n"
        "        return {method}\n"
    )
    call = 'item.model_copy(update={"title": 1})'
    root = _project(
        tmp_path, source.replace("{nested}", call).replace("{method}", call)
    )

    fixed = "copy.replace(item, title=1)"
    assert _fixed(root) == source.replace("{nested}", fixed).replace("{method}", fixed)


@pytest.mark.parametrize(
    ("imports", "expected"),
    [
        ("import copy as copying\n", "import copy as copying\nx = copying.replace("),
        ("from copy import replace\n", "from copy import replace\nx = replace("),
        ("import json\n", "import copy\nimport json\nx = copy.replace("),
        ("", "import copy\n\nx = copy.replace("),
    ],
)
def test_the_fix_uses_or_adds_the_import(
    tmp_path: Path, imports: str, expected: str
) -> None:
    calls = (
        'x = order.model_copy(update={"title": 1})\n'
        'y = order.model_copy(update={"title": 2})\n'
    )
    root = _project(tmp_path, imports + calls)

    fixed = _fixed(root)

    assert fixed.startswith(expected)
    assert "model_copy" not in fixed
    assert fixed.count("import copy") == imports.count("import copy") + (
        "copy" not in imports
    )


@pytest.mark.parametrize(
    ("imports", "extended"),
    [
        pytest.param(
            "import logging\n\nfrom pydantic import BaseModel\n",
            "import copy\nimport logging\n\nfrom pydantic import BaseModel\n",
            id="first-in-the-standard-library",
        ),
        pytest.param(
            "import abc\nimport logging\nfrom typing import Any\n",
            "import abc\nimport copy\nimport logging\nfrom typing import Any\n",
            id="between-plain-imports",
        ),
        pytest.param(
            "import abc\n\nfrom pydantic import BaseModel\n",
            "import abc\nimport copy\n\nfrom pydantic import BaseModel\n",
            id="last-in-the-standard-library",
        ),
        pytest.param(
            "from pydantic import BaseModel\n",
            "import copy\n\nfrom pydantic import BaseModel\n",
            id="new-section",
        ),
        pytest.param(
            "from .order import Order\n",
            "import copy\n\nfrom .order import Order\n",
            id="above-a-relative-import",
        ),
        pytest.param(
            "import logging\n\nfrom pydantic import BaseModel\n\n"
            "from app.items import Item\n\n"
            "from ..base import Base\nfrom . import other\nfrom .order import Order\n",
            "import copy\nimport logging\n\nfrom pydantic import BaseModel\n\n"
            "from app.items import Item\n\n"
            "from ..base import Base\nfrom . import other\nfrom .order import Order\n",
            id="all-sections",
        ),
        pytest.param(
            "from __future__ import annotations\n\nfrom pydantic import BaseModel\n",
            "from __future__ import annotations\n\nimport copy\n\n"
            "from pydantic import BaseModel\n",
            id="new-section-below-future",
        ),
        pytest.param(
            "from __future__ import annotations\n\n# about logging\nimport logging\n",
            "from __future__ import annotations\n\nimport copy\n\n"
            "# about logging\nimport logging\n",
            id="above-the-comment-of-the-next-import",
        ),
        pytest.param(
            "import abc\n\n# about logging\nimport logging\nimport zlib\n",
            "import abc\nimport copy\n\n# about logging\nimport logging\nimport zlib\n",
            id="between-imports-with-a-comment",
        ),
        pytest.param(
            "from __future__ import annotations\n",
            "from __future__ import annotations\n\nimport copy\n",
            id="only-future",
        ),
        pytest.param(
            "#!/usr/bin/env python\n# License\nimport logging\n",
            "#!/usr/bin/env python\n# License\nimport copy\nimport logging\n",
            id="below-the-file-header",
        ),
        pytest.param(
            '"""Orders."""\n\nimport logging\n\n'
            "if logging.DEBUG:\n    from app.items import Item\n\nimport zlib\n",
            '"""Orders."""\n\nimport copy\nimport logging\n\n'
            "if logging.DEBUG:\n    from app.items import Item\n\nimport zlib\n",
            id="first-block",
        ),
    ],
)
def test_the_new_import_keeps_the_order_of_ruff(
    tmp_path: Path, imports: str, extended: str
) -> None:
    body = "\n\ndef rename(order):\n    return {}\n"
    root = _project(
        tmp_path, imports + body.format('order.model_copy(update={"title": 1})')
    )
    assert_imports_sorted(root / "app")

    assert _fixed(root) == extended + body.format("copy.replace(order, title=1)")
    assert_imports_sorted(root / "app")


@pytest.mark.parametrize(
    "imports",
    [
        pytest.param("import logging\nimport json\n", id="unsorted"),
        pytest.param("import json, logging\n", id="several-modules"),
        pytest.param("import json\nimport pydantic\n", id="no-sections"),
        pytest.param("from json import dumps\nimport logging\n", id="from-first"),
        pytest.param("import json\n# isort: split\nimport logging\n", id="split"),
        pytest.param(
            "import json\n\nfrom pydantic import BaseModel\nimport yaml\n",
            id="mixed-styles",
        ),
    ],
)
def test_imports_in_another_order_get_the_line_at_the_end(
    tmp_path: Path, imports: str
) -> None:
    root = _project(tmp_path, imports + '\nx = y.model_copy(update={"title": 1})\n')

    assert _fixed(root) == f"{imports}import copy\n\nx = copy.replace(y, title=1)\n"


def test_a_new_import_above_a_function_leaves_two_blank_lines(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        'def rename(order):\n    return order.model_copy(update={"title": 1})\n',
    )

    assert _fixed(root).startswith("import copy\n\n\ndef rename")
    assert_imports_sorted(root / "app")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            """\
            def rename(order):
                return order.model_copy(
                    update={
                        "title": json.dumps("x"),
                        # The customer sees this one.
                        "lines": [
                            1,  # first
                        ],
                    }
                )
            """,
            """\
            def rename(order):
                return copy.replace(
                    order,
                    title=json.dumps("x"),
                    # The customer sees this one.
                    lines=[
                        1,  # first
                    ],
                )
            """,
            id="own-line-for-update",
        ),
        pytest.param(
            """\
            renamed = order.model_copy(update={
                "title": 1,
                "total": 2,
            })
            """,
            """\
            renamed = copy.replace(
                order,
                title=1,
                total=2,
            )
            """,
            id="joined-brackets",
        ),
        pytest.param(
            """\
            send(
                order.model_copy(
                    update={
                        "line": line.model_copy(
                            update={
                                "total": 1,
                            }
                        ),
                    }
                )
            )
            """,
            """\
            send(
                copy.replace(
                    order,
                    line=copy.replace(
                        line,
                        total=1,
                    ),
                )
            )
            """,
            id="nested",
        ),
    ],
)
def test_the_fix_writes_one_argument_per_line(
    tmp_path: Path, before: str, after: str
) -> None:
    imports = "import copy\nimport json\n\n\n"
    root = _project(tmp_path, imports + textwrap.dedent(before))

    fixed = _fixed(root)

    assert fixed == imports + textwrap.dedent(after)
    assert _formatted(fixed).endswith(textwrap.dedent(after))


def test_the_new_layout_keeps_the_lines_of_a_string(tmp_path: Path) -> None:
    text = '"""\n            indented\n            """'
    root = _project(
        tmp_path,
        "import copy\n\nx = [\n    order.model_copy(\n        update={\n"
        f'            "title": {text},\n            "note": f{text},\n'
        "        }\n    )\n]\n",
    )

    assert _fixed(root) == (
        "import copy\n\nx = [\n    copy.replace(\n        order,\n"
        f"        title={text},\n        note=f{text},\n    )\n]\n"
    )


def _formatted(source: str) -> str:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--isolated", "-"],
        input=source,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    ).stdout
