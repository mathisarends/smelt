from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
RULE = "modeling/prefer-str-enum-dispatch"
NARROW = "typing/prefer-narrow-string-parameter"
SELECT = CheckOptions(select=(RULE,))
DECODER = """
def route(relative: str, payload: bytes) -> list[str]:
    if relative == "bridge/devices":
        return devices(payload)
    if relative == "bridge/groups":
        return groups(payload)
    if relative == "bridge/state":
        return state(payload)
    if relative.startswith("bridge/"):
        return []
    return device(relative, payload)
"""
TOPICS = """
from enum import StrEnum


class BridgeTopic(StrEnum):
    DEVICES = "bridge/devices"
    GROUPS = "bridge/groups"
    STATE = "bridge/state"
    EXTENSIONS = "bridge/extensions"
"""
PUBLISHER = """
def announce(base: str):
    publish(f"{base}/bridge/devices")
    publish(f"{base}/bridge/groups")
    publish(f"{base}/bridge/state")
"""
KINDS = """
from enum import StrEnum


class Kind(StrEnum):
    A = "a"
    B = "b"
    C = "c"
    D = "d"
"""
COVER = """
class Cover:
    def open(self) -> None:
        self._move("OPEN")

    def close(self) -> None:
        self._move("CLOSE")

    def stop(self) -> None:
        self._move("STOP")

    def _move(self, command: str) -> None:
        if command == "OPEN":
            return
        if command == "CLOSE":
            return
        if command == "STOP":
            return
"""


def _project(tmp_path: Path, source: str, config: str = CONFIG, **files: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/decoder.py": source,
            **files,
        },
    )


def test_reports_the_bridge_topic_guards_from_the_issue(tmp_path: Path) -> None:
    root = _project(tmp_path, DECODER, **{"app/publisher.py": PUBLISHER})

    [finding] = violations(root, SELECT)

    assert (finding.path, finding.line, finding.column) == ("app/decoder.py", 2, 5)
    assert finding.message == (
        '3 branches compare relative with "bridge/devices", "bridge/groups" and'
        ' "bridge/state"'
    )
    assert finding.expected == {
        "subject": "relative",
        "values": ["bridge/devices", "bridge/groups", "bridge/state"],
        "branches": 3,
        "enum": None,
        "evidence": {
            "kind": "calls",
            "callee": "publish",
            "path": "app/publisher.py",
            "argument": 1,
            "prefix": "base",
            "lines": [2, 3, 4],
        },
        "python": {
            "minimum": None,
            "source": None,
            "requires_python": None,
            "uncertainty": "no declared minimum Python version",
        },
        "automatic_rewrite": False,
    }
    assert finding.hint == (
        "If the project owns these values, use a shared StrEnum for relative and the"
        " matching strings in app/publisher.py. Preserve the strings and the fallback branch."
    )


def test_names_a_project_str_enum_that_holds_every_value(tmp_path: Path) -> None:
    root = _project(tmp_path, DECODER, **{"app/protocol.py": TOPICS})

    [finding] = violations(root, SELECT)

    assert finding.expected is not None
    assert finding.expected["enum"] == "app.protocol.BridgeTopic"
    assert finding.hint == (
        "Compare relative with the members of app.protocol.BridgeTopic instead of"
        " repeating their string values."
    )


@pytest.mark.parametrize(
    ("source", "line", "message"),
    [
        (
            "def label(kind: str) -> str:\n"
            '    if kind == "a":\n'
            '        text = "A"\n'
            '    elif kind == "b":\n'
            '        text = "B"\n'
            '    elif "c" == kind:\n'
            '        text = "C"\n'
            "    else:\n"
            '        text = "?"\n'
            "    return text\n",
            2,
            '3 branches compare kind with "a", "b" and "c"',
        ),
        (
            "def label(kind: str | None) -> str:\n"
            "    if not kind:\n"
            '        return ""\n'
            '    elif kind == "a":\n'
            '        return "A"\n'
            '    elif kind == "b":\n'
            '        return "B"\n'
            '    elif kind == "c":\n'
            '        return "C"\n'
            '    return "?"\n',
            4,
            '3 branches compare kind with "a", "b" and "c"',
        ),
        (
            "def label(kind: str) -> str:\n"
            "    match kind:\n"
            '        case "a" | "b":\n'
            '            return "AB"\n'
            '        case "c":\n'
            '            return "C"\n'
            "        case _:\n"
            '            return "?"\n',
            2,
            '2 branches compare kind with "a", "b" and "c"',
        ),
        (
            "def label(kind: str) -> str:\n"
            '    if kind == "a":\n'
            '        return "A"\n'
            '    if kind == "b":\n'
            "        raise ValueError(kind)\n"
            '    if kind == "c":\n'
            '        return "C"\n'
            "    else:\n"
            '        return "?"\n',
            2,
            '3 branches compare kind with "a", "b" and "c"',
        ),
        (
            "class Event:\n"
            "    kind: str\n\n"
            "    def label(self) -> str:\n"
            '        if self.kind == "a":\n'
            '            return "A"\n'
            '        if self.kind == "b":\n'
            '            return "B"\n'
            '        if self.kind == "c":\n'
            '            return "C"\n'
            '        return "?"\n',
            5,
            '3 branches compare self.kind with "a", "b" and "c"',
        ),
        (
            "def run(commands: list[str]) -> None:\n"
            "    for command in commands:\n"
            '        if command == "a":\n'
            "            continue\n"
            '        if command == "b":\n'
            "            break\n"
            '        if command == "c":\n'
            "            continue\n",
            3,
            '3 branches compare command with "a", "b" and "c"',
        ),
    ],
    ids=["elif", "elif-after-other-test", "match", "guards-then-else", "self", "loop"],
)
def test_reports_chains_guards_and_match_statements(
    tmp_path: Path, source: str, line: int, message: str
) -> None:
    root = _project(tmp_path, source, **{"app/kinds.py": KINDS})

    [finding] = violations(root, SELECT)

    assert (finding.line, finding.message) == (line, message)


@pytest.mark.parametrize(
    "source",
    [
        "def label(kind: str) -> str:\n"
        '    if kind == "a":\n'
        '        return "A"\n'
        '    if kind == "b":\n'
        '        return "B"\n'
        '    return "?"\n',
        "def label(kind: str) -> str:\n"
        '    if kind == "a":\n'
        '        return "A"\n'
        '    if kind.startswith("b"):\n'
        '        return "B"\n'
        '    if kind == "c":\n'
        '        return "C"\n'
        '    if kind == "d":\n'
        '        return "D"\n'
        '    return "?"\n',
        "def label(kind: str) -> str:\n"
        '    if kind == "a":\n'
        '        return "A"\n'
        "    kind = kind.lower()\n"
        '    if kind == "b":\n'
        '        return "B"\n'
        '    if kind == "c":\n'
        '        return "C"\n'
        '    return "?"\n',
        "def label(kind: str) -> list[str]:\n"
        "    found = []\n"
        '    if kind == "a":\n'
        '        found.append("A")\n'
        '    if kind == "b":\n'
        '        return ["B"]\n'
        '    if kind == "c":\n'
        '        return ["C"]\n'
        "    return found\n",
        "def label(kind: str, other: str) -> str:\n"
        '    if kind == "a":\n'
        '        return "A"\n'
        '    if other == "b":\n'
        '        return "B"\n'
        '    if kind == "c":\n'
        '        return "C"\n'
        '    return "?"\n',
        "def label(kind: str) -> str:\n"
        '    if kind == "a":\n'
        '        return "A"\n'
        '    if kind == "a":\n'
        '        return "B"\n'
        '    if kind == "b":\n'
        '        return "C"\n'
        '    return "?"\n',
        "def label(kind: str) -> str:\n"
        '    if kind in ("a", "b"):\n'
        '        return "AB"\n'
        '    if kind != "c":\n'
        '        return "C"\n'
        '    if kind == "d":\n'
        '        return "D"\n'
        '    return "?"\n',
        "def label(payload: dict[str, str]) -> str:\n"
        '    if payload["kind"] == "a":\n'
        '        return "A"\n'
        '    if payload["kind"] == "b":\n'
        '        return "B"\n'
        '    if payload["kind"] == "c":\n'
        '        return "C"\n'
        '    return "?"\n',
        'def label(kind: Literal["a", "b", "c"]) -> str:\n'
        '    if kind == "a":\n'
        '        return "A"\n'
        '    if kind == "b":\n'
        '        return "B"\n'
        '    if kind == "c":\n'
        '        return "C"\n'
        '    return "?"\n',
        "class Event:\n"
        "    def __init__(self, kind: str) -> None:\n"
        "        self.kind: Kind = Kind(kind)\n\n"
        "    def label(self) -> str:\n"
        "        match self.kind:\n"
        '            case "a":\n'
        '                return "A"\n'
        '            case "b":\n'
        '                return "B"\n'
        '            case "c":\n'
        '                return "C"\n'
        '        return "?"\n',
    ],
    ids=[
        "two-values",
        "prefix-test-breaks-run",
        "reassignment-breaks-run",
        "fall-through-breaks-run",
        "other-subject-breaks-run",
        "repeated-value",
        "membership-and-inequality",
        "subscript-subject",
        "literal-parameter",
        "enum-attribute",
    ],
)
def test_ignores_shapes_the_rule_does_not_name(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source, **{"app/kinds.py": KINDS})

    assert violations(root, SELECT) == []


def test_accepts_comparisons_with_named_members(tmp_path: Path) -> None:
    source = (
        "from app.protocol import BridgeTopic\n\n\n"
        "def route(relative: str) -> str:\n"
        "    if relative == BridgeTopic.DEVICES:\n"
        '        return "devices"\n'
        "    if relative == BridgeTopic.GROUPS:\n"
        '        return "groups"\n'
        "    if relative == BridgeTopic.STATE:\n"
        '        return "state"\n'
        '    return "device"\n'
    )
    root = _project(tmp_path, source, **{"app/protocol.py": TOPICS})

    assert violations(root, SELECT) == []


def test_skips_python_versions_without_str_enum(tmp_path: Path) -> None:
    config = 'version: 4\nproject: {root_packages: [app], python_version: "3.10"}\n'
    root = _project(tmp_path, DECODER, config=config, **{"app/protocol.py": TOPICS})

    assert violations(root, SELECT) == []


def test_reports_once_on_python_3_11(tmp_path: Path) -> None:
    config = 'version: 4\nproject: {root_packages: [app], python_version: "3.11"}\n'
    root = _project(tmp_path, DECODER, config=config, **{"app/protocol.py": TOPICS})

    [finding] = violations(root, SELECT)

    assert finding.expected is not None
    assert finding.expected["python"]["minimum"] == "3.11"


def test_leaves_a_narrowed_parameter_to_the_narrow_string_rule(tmp_path: Path) -> None:
    root = _project(tmp_path, COVER)

    findings = violations(root, CheckOptions(select=(RULE, NARROW)))

    assert [finding.rule for finding in findings] == [NARROW]


def test_reports_a_narrowed_parameter_while_the_narrow_string_rule_is_off(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, COVER)

    [finding] = violations(root, SELECT)

    assert finding.expected is not None
    assert (finding.line, finding.expected["subject"]) == (12, "command")


def test_ignores_tests(tmp_path: Path) -> None:
    root = _project(
        tmp_path, "", **{"tests/test_decoder.py": DECODER, "app/protocol.py": TOPICS}
    )

    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    "other",
    [
        "",
        PUBLISHER.replace("base}/bridge/groups", "different}/bridge/groups"),
        PUBLISHER.replace("publish(f", "publish(1, f", 1),
        PUBLISHER.replace("publish(", "other(", 1),
        PUBLISHER.replace("bridge/groups", "bridge/groups/extra"),
        PUBLISHER.replace("{base}", "{get_base()}"),
        PUBLISHER.replace("{base}", "{base!r}"),
        PUBLISHER.replace("publish(", "publish(*args, "),
        PUBLISHER.replace("bridge/groups", "bridge/state"),
        DECODER.replace("bridge/state", "bridge/other"),
        TOPICS + TOPICS.replace("BridgeTopic", "OtherTopic"),
    ],
)
def test_requires_independent_evidence_for_every_value(
    tmp_path: Path, other: str
) -> None:
    root = _project(tmp_path, DECODER, **{"app/other.py": other})
    assert violations(root, SELECT) == []


def test_a_second_decision_in_the_same_function_is_not_independent(
    tmp_path: Path,
) -> None:
    source = DECODER + DECODER[DECODER.index("    if relative") :]
    root = _project(tmp_path, source)
    assert violations(root, SELECT) == []


def test_does_not_count_arguments_in_dispatch_itself(tmp_path: Path) -> None:
    source = (
        DECODER.replace("devices(payload)", 'publish("bridge/devices")')
        .replace("groups(payload)", 'publish("bridge/groups")')
        .replace("state(payload)", 'publish("bridge/state")')
    )
    root = _project(tmp_path, source)
    assert violations(root, SELECT) == []


def test_another_function_can_dispatch_in_different_order(tmp_path: Path) -> None:
    source = (
        DECODER
        + """
def label(topic: str):
    match topic:
        case "bridge/state": return 1
        case "bridge/devices": return 2
        case "bridge/groups": return 3
"""
    )
    root = _project(tmp_path, source)
    first, second = violations(root, SELECT)
    assert first.expected is not None
    assert first.expected["evidence"] == {
        "kind": "dispatch",
        "path": "app/decoder.py",
        "line": second.line,
    }
    assert second.expected is not None
    assert second.expected["evidence"]["line"] == first.line


def test_no_evidence_from_tests_or_other_root_packages(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        DECODER,
        config=CONFIG.replace("[app]", "[app, lib]"),
        **{
            "lib/__init__.py": "",
            "lib/topics.py": TOPICS,
            "lib/router.py": PUBLISHER,
            "tests/test_publish.py": PUBLISHER,
        },
    )
    assert violations(root, SELECT) == []
