from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_SERVER = "fastapi-canon/redundant-server-name"
_CHANNEL = "fastapi-canon/redundant-channel-name"
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
_IMPORTS = "from fastapi_canon.integrations.mcp import McpServer as S\nfrom fastapi_canon.websockets import WebSocketChannel as C\n"


def test_roles_are_independent_and_registrations_can_live_elsewhere(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/catalog.py": _IMPORTS
            + "catalog_server = S('catalog')\n_catalog_channel = C()\n@_catalog_channel.stream()\ndef updates(): ...\n",
            "app/tools.py": "from .catalog import catalog_server\n@catalog_server.tool()\ndef lookup(): ...\n",
        },
    )
    assert violations(root) == []
    for rule, line, name in [(_SERVER, 3, "server"), (_CHANNEL, 4, "_channel")]:
        found = violations(root, CheckOptions(select=(rule,)))
        assert codes_at(found) == [(rule, "app/catalog.py", line)]
        assert found[0].expected is not None
        assert found[0].expected["suggested_name"] == name


@pytest.mark.parametrize(
    "body",
    [
        "a_server = S()\nb_server = S()\na_channel = C()\nb_channel = C()",
        "server = x\na_server = S()\nchannel = y\na_channel = C()",
        "a_server = S()\na_server = x\na_channel = C()\na_channel = y",
        "S = x\nC = y\na_server = S()\na_channel = C()",
        "def build():\n    a_server = S()\n    a_channel = C()",
        "from app.x import server as a_server, channel as a_channel",
        "a_server = Other()\na_channel = Different()",
        "server = S()\n_channel = C()",
    ],
)
def test_ambiguous_or_unrelated_bindings_stay_quiet(tmp_path: Path, body: str) -> None:
    root = write_project(
        tmp_path, {"smelt.yml": _CONFIG, "app/__init__.py": _IMPORTS + body}
    )
    assert violations(root, CheckOptions(select=(_SERVER, _CHANNEL))) == []
