from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


_POLICY = "version: 5\nproject: {root_packages: [app]}\n"
_PACK = """{
  "format": 1,
  "namespace": "example-sdk",
  "rules": [
    {
      "name": "runner-name",
      "imports": ["sample"],
      "doc": {
        "summary": "Use a short name for the runner.",
        "canonical": "Name the sole runner runner.",
        "fix": "Rename this runner and its uses."
      },
      "selector": {
        "kind": "instance-name",
        "constructors": ["sample.Runner"],
        "name": "runner"
      }
    }
  ]
}
"""


def _install(root: Path, pack: str) -> None:
    write_project(
        root,
        {
            "example_sdk-1.dist-info/METADATA": "Metadata-Version: 2.1\nName: example-sdk\nVersion: 1\n",
            "example_sdk-1.dist-info/RECORD": "sample/smelt/example-sdk.json,,\n",
            "sample/__init__.py": 'raise AssertionError("imported the package")',
            "sample/smelt/example-sdk.json": pack,
        },
    )


def test_external_pack_runs_offline_and_keeps_local_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    site = tmp_path / "site"
    _install(site, _PACK)
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY
            + "extensions: [package:example-sdk, .smelt/rules/*.py]\n",
            ".smelt/rules/custom.py": 'from smelt.rules import classes, forbid\nforbid("project/helper",classes.named("Helper"),hint="Use a precise name.")',
            "app/__init__.py": "from sample import Runner as R\nweb_runner = R()\nclass Helper: ...\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    snapshot = tmp_path / ".smelt/extensions/example-sdk.json"
    with monkeypatch.context() as installed:
        installed.syspath_prepend(str(site))
        assert main(["extensions", "check"]) == 1
        assert not snapshot.exists()
        assert main(["extensions", "sync"]) == 0
        assert main(["extensions", "check"]) == 0
        _install(site, _PACK.replace("a short name", "a simple name"))
        assert main(["extensions", "check"]) == 1
        assert "a short name" in snapshot.read_text(encoding="utf-8")
        assert main(["extensions", "sync"]) == 0
    assert main(["check"]) == 0
    assert main(["explain", "example-sdk/runner-name"]) == 0
    assert "a simple name" in capsys.readouterr().out
    assert (
        main(["check", "--select", "example-sdk,project/helper", "--format", "json"])
        == 1
    )
    findings = json.loads(capsys.readouterr().out)["violations"]
    assert {item["rule"] for item in findings} == {
        "example-sdk/runner-name",
        "project/helper",
    }
    assert main(["extensions", "check"]) == 2


def test_local_pack_defines_its_own_response_vocabulary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pack = json.loads(_PACK)
    pack["rules"][0]["name"] = "empty-result"
    pack["rules"][0]["selector"] = {
        "kind": "redundant-response",
        "constructors": ["sample.Runner"],
        "methods": ["handle"],
        "responses": ["sample.Reply"],
        "contracts": ["sample.Empty"],
        "status": 205,
        "constants": ["sample.RESET"],
        "replacement": "Empty()",
        "handler": "Sample handler",
        "keywords": {
            "skip_constructor": ["custom"],
            "skip_decorator": ["skip"],
            "model": "schema",
            "status": "code",
            "contract": "result",
            "contract_status": "number",
            "contract_metadata": ["note"],
        },
    }
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY
            + "extensions: [.smelt/sample.json]\nrules: {example-sdk/empty-result: on}\n",
            ".smelt/sample.json": json.dumps(pack),
            "app/__init__.py": """
                from sample import Runner, Reply, RESET
                runner = Runner()
                @runner.handle(code=205)
                def clear():
                    return Reply(code=RESET)
                @runner.handle(skip=True)
                def keep():
                    return Reply(code=205)
            """,
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["check", "--format", "concise"]) == 1
    out = capsys.readouterr().out
    assert "Replace code with result=Empty()" in out
    assert "keep" not in out


def test_bundled_pack_is_optional_and_supports_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY,
            "app/__init__.py": "from fastapi import APIRouter\napi = APIRouter()\n@api.get('/')\ndef home(): ...\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    code = "fastapi/missing-route-contract"
    assert main(["check", "--select", code]) == 2
    assert "package:smelt-cli/fastapi" in capsys.readouterr().err
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY
            + f"extensions: [package:smelt-cli/fastapi]\nrules: {{{code}: on}}\n"
        },
    )
    assert main(["extensions", "sync"]) == 0
    assert main(["context", "app/__init__.py", "--guide"]) == 0
    assert code in capsys.readouterr().out
    assert main(["check"]) == 1
    assert "operation_id" in capsys.readouterr().out


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param(
            _PACK.replace('"format": 1', '"format": 2'), id="unsupported-format"
        ),
        pytest.param(_PACK.replace("example-sdk", "wrong"), id="namespace"),
        pytest.param(
            _PACK.replace("instance-name", "python-callback"), id="executable"
        ),
        pytest.param(
            _PACK.replace('"name": "runner"', '"extra": true, "name": "runner"'),
            id="unknown-option",
        ),
        pytest.param(_PACK.replace('"sample.Runner"', '"Runner"'), id="unqualified"),
    ],
)
def test_bad_pack_cannot_partially_replace_snapshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str
) -> None:
    site = tmp_path / "site"
    _install(site, invalid)
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY
            + "extensions: [package:smelt-cli/fastapi, package:example-sdk]\n"
        },
    )
    assert main(["extensions", "sync"]) == 2
    assert not (tmp_path / ".smelt/extensions").exists()


@pytest.mark.parametrize(
    "spec",
    [
        "package:../bad",
        "package:example-sdk/../bad",
        "package:smelt-cli/fastapi, package:smelt-cli/fastapi",
    ],
)
def test_invalid_or_duplicate_sources_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: str
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(tmp_path, {"smelt.yml": _POLICY + f"extensions: [{spec}]\n"})
    assert main(["extensions", "sync"]) == 2
    assert not (tmp_path / ".smelt/extensions").exists()
