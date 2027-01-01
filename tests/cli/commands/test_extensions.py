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


@pytest.mark.parametrize("pack", ["fastapi", "fastapi-canon"])
def test_removed_packs_cannot_be_synced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pack: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path, {"smelt.yml": _POLICY + f"extensions: [package:smelt-cli/{pack}]\n"}
    )
    assert main(["extensions", "sync"]) == 2
    error = capsys.readouterr().err
    assert f"package:smelt-cli/{pack}" in error
    assert "smelt config migrate" in error
    assert not (tmp_path / ".smelt/extensions").exists()


def test_bundled_pack_is_optional_and_supports_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY,
            "app/__init__.py": """
                from dishka import Provider, provide
                class Query:
                    def __init__(self, db: Database): ...
                class Queries(Provider):
                    @provide
                    def query(self, db: Database) -> Query:
                        return Query(db)
            """,
        },
    )
    monkeypatch.chdir(tmp_path)
    code = "dishka/redundant-provider"
    assert main(["check", "--select", code]) == 2
    assert "package:smelt-cli/dishka" in capsys.readouterr().err
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY
            + f"extensions: [package:smelt-cli/dishka]\nrules: {{{code}: on}}\n"
        },
    )
    assert main(["extensions", "sync"]) == 0
    assert main(["context", "app/__init__.py", "--guide"]) == 0
    assert code in capsys.readouterr().out
    assert main(["check"]) == 1
    assert code in capsys.readouterr().out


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
            + "extensions: [package:smelt-cli/dishka, package:example-sdk]\n"
        },
    )
    assert main(["extensions", "sync"]) == 2
    assert not (tmp_path / ".smelt/extensions").exists()


@pytest.mark.parametrize(
    "spec",
    [
        "package:../bad",
        "package:example-sdk/../bad",
        "package:smelt-cli/dishka, package:smelt-cli/dishka",
    ],
)
def test_invalid_or_duplicate_sources_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: str
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(tmp_path, {"smelt.yml": _POLICY + f"extensions: [{spec}]\n"})
    assert main(["extensions", "sync"]) == 2
    assert not (tmp_path / ".smelt/extensions").exists()


_SOURCE = """\
from smelt.style import RulePack, instances

sdk = RulePack("example-sdk")
sdk.require(
    "runner-name",
    instances.of("sample.Runner").when_unique().named("runner"),
    hint="Use runner here.",
)
"""


@pytest.mark.parametrize("layout", ["src", "."])
def test_build_discovers_the_package_and_checks_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path, {".smelt/pack.py": _SOURCE, f"{layout}/example_sdk/__init__.py": ""}
    )
    output = tmp_path / layout / "example_sdk/smelt/example-sdk.json"
    assert main(["extensions", "build", "--check"]) == 1
    assert not output.parent.exists()
    assert main(["extensions", "build"]) == 0
    original = output.read_bytes()
    pack = json.loads(original)
    assert pack["format"] == 2
    assert pack["domain"] == "style"
    assert pack["namespace"] == "example-sdk"
    [rule] = pack["rules"]
    assert rule["selector"]["kind"] == "instance-name"
    assert rule["imports"] == ["sample"]
    assert rule["doc"]["canonical"] == "Use runner here."
    assert rule["doc"]["summary"] == rule["doc"]["fix"] == "Use runner here."
    before = output.stat().st_mtime_ns
    assert main(["extensions", "build", "--check"]) == 0
    assert main(["extensions", "build"]) == 0
    assert output.stat().st_mtime_ns == before
    write_project(tmp_path, {".smelt/pack.py": _SOURCE.replace("here", "instead")})
    assert main(["extensions", "build", "--check"]) == 1
    assert output.read_bytes() == original
    assert main(["extensions", "build"]) == 0
    assert output.read_bytes() == original.replace(b"here", b"instead")


def test_build_sync_and_check_use_only_static_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    source = _SOURCE.replace(
        'hint="Use runner here.",',
        'summary="Keep the runner name short.", hint="Use runner here.",',
    )
    write_project(
        tmp_path,
        {
            "sdk.py": source,
            "smelt.yml": _POLICY
            + "extensions: [package:example-sdk]\nrules: {example-sdk/runner-name: on}\n",
            "app/__init__.py": "from sample import Runner as R\njob_runner = R()\n",
        },
    )
    assert (
        main(["extensions", "build", "sdk.py", "--output", "dist/example-sdk.json"])
        == 0
    )
    site = tmp_path / "site"
    _install(site, (tmp_path / "dist/example-sdk.json").read_text(encoding="utf-8"))
    with monkeypatch.context() as installed:
        installed.syspath_prepend(str(site))
        assert main(["extensions", "sync"]) == 0
    assert main(["explain", "example-sdk/runner-name"]) == 0
    assert "Keep the runner name short." in capsys.readouterr().out
    assert main(["check", "--format", "concise"]) == 1
    assert "Use runner here." in capsys.readouterr().out
    write_project(
        tmp_path, {"app/__init__.py": "from sample import Runner as R\nrunner = R()\n"}
    )
    assert main(["check"]) == 0


def test_installed_pack_resolves_scopes_in_the_consuming_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path,
        {
            ".smelt/pack.py": """
                from smelt.rules import RulePack, classes
                pack = RulePack("example-sdk")
                pack.forbid(
                    "helper",
                    classes.named("Helper").in_member("services/one").in_layer("core"),
                    hint="Name the responsibility.",
                )
            """,
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
            "smelt.yml": """
                version: 5
                project: {workspace: uv}
                extensions: [package:example-sdk]
                rules: {example-sdk/helper: on}
            """,
        },
    )
    for name in ("one", "two"):
        write_project(
            tmp_path,
            {
                f"services/{name}/smelt.yml": (
                    f"architecture:\n  layer_root: {name}\n  layers:\n    core: []\n"
                ),
                f"services/{name}/src/{name}/__init__.py": "class Helper: ...",
                f"services/{name}/src/{name}/core/__init__.py": "class Helper: ...",
            },
        )
    assert main(["extensions", "build", "-o", "example-sdk.json"]) == 0
    site = tmp_path / "site"
    _install(site, (tmp_path / "example-sdk.json").read_text(encoding="utf-8"))
    with monkeypatch.context() as installed:
        installed.syspath_prepend(str(site))
        assert main(["extensions", "sync"]) == 0
        assert main(["extensions", "check"]) == 0
    capsys.readouterr()
    assert main(["check", "--format", "json"]) == 1
    [finding] = json.loads(capsys.readouterr().out)["violations"]
    assert finding["rule"] == "example-sdk/helper"
    assert finding["path"] == "services/one/src/one/core/__init__.py"


@pytest.mark.parametrize(
    ("module", "identity"),
    [
        pytest.param("smelt.rules", {"format": 1}, id="inferred-domain"),
        pytest.param("smelt.style", {"format": 2, "domain": "style"}, id="style"),
    ],
)
def test_the_module_of_a_pack_decides_its_domain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    module: str,
    identity: dict[str, object],
) -> None:
    monkeypatch.chdir(tmp_path)
    source = _SOURCE.replace("smelt.style", module)
    write_project(tmp_path, {".smelt/pack.py": source})
    assert main(["extensions", "build", "-o", ".smelt/pack.json"]) == 0
    pack = json.loads((tmp_path / ".smelt/pack.json").read_text(encoding="utf-8"))
    assert {
        key: value for key, value in pack.items() if key in {"format", "domain"}
    } == identity


def test_an_architecture_pack_runs_every_rule_under_architecture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path,
        {
            ".smelt/pack.py": """
                from smelt.architecture import RulePack, calls, identifiers
                JOB_MODULES = ("app.jobs", "app.jobs.**")
                pack = RulePack("team")
                pack.require("job-placement", calls.to("sample.Job").only_in_modules(*JOB_MODULES), hint="Move the job.")
                pack.forbid("names", identifiers.containing_words("ticker").not_in_package("app.trading"), hint="Move it.")
            """,
            "smelt.yml": _POLICY
            + "extensions: [.smelt/team.json]\nrules: {team/job-placement: on, team/names: on}\n",
            "app/__init__.py": "from sample import Job\nJob()\nticker = 1\n",
            "app/jobs.py": "from sample import Job\nJob()\n",
            "app/trading.py": "ticker = 1\n",
        },
    )
    assert main(["extensions", "build", "-o", ".smelt/team.json"]) == 0
    capsys.readouterr()
    assert main(["style", "check", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["violations"] == []
    assert main(["architecture", "check", "--format", "json"]) == 1
    found = json.loads(capsys.readouterr().out)["violations"]
    assert sorted((item["rule"], item["path"], item["line"]) for item in found) == [
        ("team/job-placement", "app/__init__.py", 2),
        ("team/names", "app/__init__.py", 3),
    ]


@pytest.mark.parametrize(
    ("identity", "message"),
    [
        pytest.param('"format": 2,', "needs a domain", id="no-domain"),
        pytest.param(
            '"format": 1, "domain": "style",', "has no domain", id="early-domain"
        ),
        pytest.param(
            '"format": 2, "domain": "layout",', "unknown variant", id="unknown-domain"
        ),
        pytest.param('"format": 3,', "expected 1 or 2", id="later-format"),
    ],
)
def test_a_pack_states_its_domain_from_format_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    identity: str,
    message: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY + "extensions: [.smelt/example-sdk.json]\n",
            ".smelt/example-sdk.json": _PACK.replace('"format": 1,', identity),
            "app/__init__.py": "",
        },
    )
    assert main(["check"]) == 2
    assert message in capsys.readouterr().err


def test_packs_share_scoped_require_and_forbid_selectors_with_local_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path,
        {
            ".smelt/pack.py": """
            from smelt.rules import RulePack, calls, classes, imports
            pack = RulePack("team")
            pack.require("job-placement", calls.to("sample.Job").only_in_modules("app.jobs"), hint="Move the job.")
            pack.forbid("helper", classes.named("Helper").in_package("app.jobs"), hint="Name the task.")
            pack.forbid("transport", imports.from_package("app.jobs").to_package("app.web"), hint="Drop the import.")
        """,
            "smelt.yml": _POLICY + "extensions: [.smelt/team.json]\n",
            "app/__init__.py": "",
            "app/web.py": "from sample import Job\nJob()\nclass Helper: ...\n",
            "app/jobs.py": "from sample import Job\nimport app.web\nJob()\nclass Helper: ...\n",
        },
    )
    assert main(["extensions", "build", "-o", ".smelt/team.json"]) == 0
    capsys.readouterr()
    assert main(["check", "--select", "team", "--format", "json"]) == 1
    findings = json.loads(capsys.readouterr().out)["violations"]
    assert sorted(item["rule"] for item in findings) == [
        "team/helper",
        "team/job-placement",
        "team/transport",
    ]
    assert main(["architecture", "check", "--select", "team", "--format", "json"]) == 1
    boundaries = json.loads(capsys.readouterr().out)["violations"]
    assert sorted(item["rule"] for item in boundaries) == [
        "team/job-placement",
        "team/transport",
    ]


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param('open("executed", "w")\n' + _SOURCE, id="top-level-call"),
        pytest.param(
            _SOURCE.replace('"Use runner here."', 'open("executed", "w")'),
            id="evaluated-option",
        ),
        pytest.param(_SOURCE.replace("sample.Runner", "Runner"), id="unqualified"),
        pytest.param(
            _SOURCE.replace("example-sdk", "../unsafe"), id="unsafe-namespace"
        ),
        pytest.param(_SOURCE.replace("example-sdk", "project"), id="reserved"),
        pytest.param(
            _SOURCE.replace("runner-name", "example-sdk/runner-name"), id="full-id"
        ),
        pytest.param(
            _SOURCE + _SOURCE[_SOURCE.index("sdk.require") :], id="duplicate-id"
        ),
        pytest.param(
            _SOURCE.replace("sdk.require", "other.require"), id="wrong-receiver"
        ),
        pytest.param(
            _SOURCE.replace("hint=", "unrecognized=True, hint="), id="unknown-option"
        ),
        pytest.param(_SOURCE.replace("hint=", "**options, hint="), id="unpacking"),
        pytest.param(
            _SOURCE.replace("RulePack, instances", "RulePack"), id="missing-import"
        ),
        pytest.param(
            _SOURCE.replace("sdk.require(", "other = RulePack('other')\nsdk.require("),
            id="multiple-packs",
        ),
        pytest.param(
            'from smelt.style import RulePack\nsdk = RulePack("empty")\n', id="empty"
        ),
        pytest.param("def missing(", id="syntax"),
    ],
)
def test_bad_sources_are_never_executed_or_published(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    invalid: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(tmp_path, {".smelt/pack.py": invalid, "existing.json": _PACK})
    assert main(["extensions", "build", "-o", "existing.json"]) == 2
    assert "pack.py" in capsys.readouterr().err
    assert not (tmp_path / "executed").exists()
    assert (tmp_path / "existing.json").read_text(encoding="utf-8") == _PACK


def test_build_requires_an_unambiguous_output_and_protects_unrelated_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    write_project(
        tmp_path,
        {
            ".smelt/pack.py": _SOURCE,
            "src/example_sdk/__init__.py": "",
            "example_sdk/__init__.py": "",
            "data.json": "{}",
        },
    )
    assert main(["extensions", "build"]) == 2
    assert main(["extensions", "build", "-o", ".smelt/pack.py"]) == 2
    assert main(["extensions", "build", "-o", "data.json"]) == 2
    assert (tmp_path / "data.json").read_bytes() == b"{}"
    assert not (tmp_path / "src/example_sdk/smelt").exists()
    assert not (tmp_path / "example_sdk/smelt").exists()
