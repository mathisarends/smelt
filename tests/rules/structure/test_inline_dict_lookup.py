from pathlib import Path

import pytest

from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "idioms/inline-dict-lookup"
_SELECT = CheckOptions(select=(_RULE,))
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"


def test_embedded_lookups_report_the_dictionary_span(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                flags = [{True: 'on', False: 'off', None: 'unknown'}[available]]
                label = {
                    State.OK: ok(), State.FAIL: failure, ns.State.WAIT: wait()
                }.get(state, fallback())
                def format_size(scale):
                    return prefix + ({"": "", "k": "K", "m": "M"}[scale])
                emit({-1: low, 0: middle, 1: high}.get(code))
                """,
        },
    )
    assert violations(root) == []
    found = violations(root, _SELECT)
    assert [(item.line, item.column) for item in found] == [
        (1, 10),
        (2, 9),
        (6, 22),
        (7, 6),
    ]
    assert found[0].expected == {"form": "subscript", "entries": 3}
    assert found[1].expected == {"form": "get", "entries": 3}
    assert (found[1].end_line, found[1].end_column) == (4, 2)
    assert found[0].severity == Severity.HINT
    assert found[0].fix is None


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("def f(): return (({1:a, 2:b, 3:c}[k]))", id="return"),
        pytest.param(
            "def f(): return ({1:a, 2:b, 3:c}.get(k, make()))", id="return-get"
        ),
        pytest.param("x = {1:a, 2:b}.get(k)", id="small"),
        pytest.param("x = {i: f(i) for i in items}[k]", id="comprehension"),
        pytest.param("x = {1:a, 2:b, **others}[k]", id="unpack"),
        pytest.param("x = {1:a, 2:b, f():c}[k]", id="computed"),
        pytest.param("x = {1:a, 2:b, f().code:c}[k]", id="computed-base"),
        pytest.param("{1:a, 2:b, 3:c}[k] = v", id="store"),
        pytest.param("del {1:a, 2:b, 3:c}[k]", id="delete"),
        pytest.param("x = {1:a, 2:b, 3:c}.pop(k)", id="other-method"),
        pytest.param("x = {1:a, 2:b, 3:c}.get(*args)", id="starred"),
        pytest.param("x = {1:a, 2:b, 3:c}.get(k, default=v)", id="keyword"),
        pytest.param("x = {1:a, 2:b, 3:c}.get()", id="missing-key"),
        pytest.param("x = {1:a, 2:b, 3:c}.get(k, v, w)", id="too-many"),
        pytest.param(
            "SCALE = {'':1, 'k':1000, 'm':1000000}\nx = n * SCALE[k]", id="named"
        ),
    ],
)
def test_preserves_other_mapping_uses(tmp_path: Path, source: str) -> None:
    root = write_project(tmp_path, {"smelt.yml": _CONFIG, "app/__init__.py": source})
    assert violations(root, _SELECT) == []


def test_suppression_and_independent_dictionary_rules(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG
            + """\
rules:
  idioms/inline-dict-lookup: warning
  idioms/conditional-dict-unpacking: error
  modeling/anonymous-dict-return: hint
""",
            "app/__init__.py": """\
                x = {1:a, 2:b, 3:c}[k]  # smelt: ignore[idioms/inline-dict-lookup] -- generated
                y = {1:a, 2:b, 3:c}[k]
                z = {1:a, 2:b, **(more if flag else {})}[k]
                def row():
                    return {"a": a, "b": b, "c": c, "d": d}
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        (_RULE, "app/__init__.py", 2),
        ("idioms/conditional-dict-unpacking", "app/__init__.py", 3),
        ("modeling/anonymous-dict-return", "app/__init__.py", 5),
    ]
    assert found[0].severity == Severity.WARNING
