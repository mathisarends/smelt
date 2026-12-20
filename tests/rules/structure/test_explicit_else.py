from pathlib import Path

import pytest

from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "idioms/prefer-explicit-else"
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
_SELECT = CheckOptions(select=(_RULE,))


def test_final_actions_include_logging_and_awaited_calls(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                async def send_audio(self, chunk):
                    if not self.is_connected:
                        logger.warning("Cannot send audio")
                        return
                    await self._media.send_audio(chunk)

                async def toggle(self, confirm=False):
                    if self.value_toggle is not None and not confirm:
                        await self._send(self.value_toggle, confirm=False)
                        return
                    await self._send(self.value_off if self.is_on else self.value_on, confirm=confirm)

                def outer():
                    def choose():
                        ready = check()
                        if ready:
                            accept()
                            return
                        reject()
                """,
        },
    )
    assert violations(root) == []
    found = violations(root, _SELECT)
    assert codes_at(found) == [
        (_RULE, "app/__init__.py", 2),
        (_RULE, "app/__init__.py", 8),
        (_RULE, "app/__init__.py", 16),
    ]
    assert found[0].column == 5
    assert found[0].expected == {
        "return": {"line": 4, "column": 9},
        "following_action": {"line": 5, "column": 5},
    }
    assert found[0].fix is None


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("if missing: return\nsend()", id="empty-guard"),
        pytest.param("if ok: yes(); return None\nno()", id="explicit-none"),
        pytest.param("if ok: yes(); return 1\nno()", id="value"),
        pytest.param("if ok: yes(); raise Error\nno()", id="raise"),
        pytest.param("if ok: yes(); return\nelse: no()\ndone()", id="else"),
        pytest.param("if ok: yes(); return\nelif late: wait()\nno()", id="elif"),
        pytest.param("if ok: yes(); return\nno()\ndone()", id="extra-work"),
        pytest.param("if ok: log(); yes(); return\nno()", id="long-branch"),
        pytest.param("if ok: x = yes(); return\nno()", id="assignment"),
        pytest.param("if ok: yes(); return\nawait pending", id="await-value"),
        pytest.param("for x in xs:\n    if ok: yes(); return\n    no()", id="loop"),
        pytest.param(
            "try: run()\nexcept Error:\n    if ok: yes(); return\n    no()",
            id="handler",
        ),
        pytest.param("if ok: yes()\nelse: no()", id="explicit"),
        pytest.param(
            "if self.value_toggle is not None and not confirm: await self._send(self.value_toggle, confirm=False)\nelse: await self._send(self.value_off if self.is_on else self.value_on, confirm=confirm)",
            id="toggle",
        ),
        pytest.param(
            "if not connected: logger.warning('offline')\nelse: await media.send(chunk)",
            id="send",
        ),
    ],
)
def test_preserves_other_control_flow(tmp_path: Path, body: str) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "async def run():\n    " + body.replace("\n", "\n    "),
        },
    )
    assert violations(root, _SELECT) == []


def test_severity_and_suppression_at_the_if(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG + f"rules: {{{_RULE}: error}}\n",
            "app/__init__.py": """\
                def first():
                    if ready: send(); return
                    defer()
                def second():
                    if ready:  # smelt: ignore[idioms/prefer-explicit-else] -- generated
                        send()
                        return
                    defer()
                """,
        },
    )
    [found] = violations(root)
    assert (found.line, found.severity) == (2, Severity.ERROR)
