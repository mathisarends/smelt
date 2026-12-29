from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from smelt.cli.commands import extract
from smelt.cli.file_replacement import replace_file
from smelt.config import load_config
from tests.cli.conftest import run_cli
from tests.config.conftest import workspace
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


_COMMAND = ("config", "extract-architecture")
_TARGET = ".smelt/architecture.smelt"
_POLICY = """\
version: 5
project: {root_packages: [app]}
architecture:
  features: {root: app.units, layer_paths: by_name}
  layers:
    api: []
    use: [api]
    tasks: [api, use]
  cross_feature:
    allow:
      # Two callers also run background tasks
      orders.use: [items.api, payments.api]
      orders.tasks: [items.api, payments.api]
      cart.use: [orders.api, orders.use]
  third_party: {api: deny, use: {default: deny, allow: [attrs]}, tasks: allow}
  import_graph: {transitive: true}
  wiring: [app.units.*.provider]
  packages:
    units: {match: 'app.units.*', public: [api]}
"""


def test_preview_and_write_preserve_explicit_grants_and_legacy_settings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(tmp_path, {"smelt.yml": _POLICY})
    path = tmp_path / "smelt.yml"
    target = tmp_path / _TARGET
    args = ("--config", str(path), *_COMMAND)
    original = load_config(path).config.architecture

    status, preview, error = run_cli(capsys, *args)

    assert status == 0, error
    assert path.read_text("utf-8") == _POLICY
    assert not target.exists()
    assert "between features {" in preview
    assert "orders -> items, payments" in preview
    assert "deny cart.tasks -> orders.api" in preview
    assert "allow cart.use -> orders.use" in preview
    assert "use   -> attrs" in preview

    assert main([*args, "--write"]) == 0
    assert target.read_text("utf-8") == preview
    assert "# Two callers also run background tasks" in preview + path.read_text(
        "utf-8"
    )
    loaded = load_config(path)
    extracted = loaded.config.architecture

    assert sorted(extracted.cross_feature.labels()) == sorted(
        original.cross_feature.labels()
    )
    assert extracted.layers == original.layers
    assert extracted.import_graph.transitive
    assert extracted.wiring_scope == "project"
    assert extracted.packages == original.packages
    assert loaded.source_for("architecture.cross_feature.allow") == target.as_posix()
    assert loaded.source_for("architecture.wiring") == path.as_posix()
    assert loaded.source_for("architecture.packages.units") == path.as_posix()
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0
    assert target.read_text("utf-8") == preview


def test_a_flat_member_gets_a_local_file_without_changing_the_root(
    tmp_path: Path,
) -> None:
    workspace(
        tmp_path,
        {
            "services/api/smelt.yml": """
                architecture:
                  layers: {api: [], runtime: [api]}
                  layer_modules: {api: [api.models, api.errors], runtime: [api]}
            """,
        },
    )
    root = tmp_path / "smelt.yml"
    original = root.read_bytes()
    member = tmp_path / "services/api/smelt.yml"

    assert main(["--config", str(member), *_COMMAND, "--write"]) == 0
    assert root.read_bytes() == original
    assert member.read_text("utf-8") == f"architecture: {_TARGET}\n"
    text = (member.parent / _TARGET).read_text("utf-8")

    assert "api     = models, errors" in text
    assert "runtime = ." in text


@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        (
            "layer_modules: {core: [app], driver: [worker]}",
            "root .",
        ),
        (
            "layer_root: app\n  layer_modules: {driver: [worker]}",
            "root app",
        ),
        (
            "features: {root: app.plugins, include_modules: true}\n"
            "  layer_modules: {core: [app], driver: [app.plugins]}",
            "driver = plugins",
        ),
        (
            "features: {root: app.units, layer_paths: by_name}\n"
            "  layer_modules: {driver: [app.metrics]}",
            "driver = metrics",
        ),
    ],
)
def test_groups_and_coexisting_layout_options_survive_extraction(
    tmp_path: Path, placement: str, expected: str
) -> None:
    policy = (
        "version: 5\nproject: {root_packages: [app, worker]}\n"
        "architecture:\n  layers: {core: [], driver: [core]}\n"
        f"  {placement}\n"
    )
    write_project(tmp_path, {"smelt.yml": policy})
    path = tmp_path / "smelt.yml"
    original = load_config(path).config.architecture

    assert main(["--config", str(path), *_COMMAND, "--write"]) == 0
    assert expected in (tmp_path / _TARGET).read_text("utf-8")
    assert load_config(path).config.architecture == original


def test_config_show_reports_both_inputs_and_field_owners(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                architecture:
                  file: .smelt/architecture.smelt
                  import_graph: {transitive: true}
            """,
            _TARGET: "root app\nlayers { api -> [] }\n",
            "app/__init__.py": "",
            "app/api.py": "",
        },
    )
    path = tmp_path / "smelt.yml"
    status, output, error = run_cli(
        capsys, "--config", str(path), "config", "show", "--sources", "--format", "json"
    )

    assert status == 0, error
    data = json.loads(output)
    assert data["sources"] == [(tmp_path / _TARGET).as_posix(), path.as_posix()]
    assert data["origins"]["architecture.layers.api"] == (tmp_path / _TARGET).as_posix()
    assert data["origins"]["architecture.import_graph.transitive"] == path.as_posix()
    assert data["config"]["architecture"]["layers"] == {"api": []}


def test_an_existing_file_is_never_overwritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(tmp_path, {"smelt.yml": _POLICY, _TARGET: "keep me"})
    path = tmp_path / "smelt.yml"

    status, _, error = run_cli(capsys, "--config", str(path), *_COMMAND, "--write")

    assert status == 2
    assert "already exists" in error
    assert path.read_text("utf-8") == _POLICY
    assert (tmp_path / _TARGET).read_text("utf-8") == "keep me"


def test_a_concurrent_policy_edit_does_not_leave_an_orphaned_layout(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_project(tmp_path, {"smelt.yml": _POLICY})
    path = tmp_path / "smelt.yml"
    edited = _POLICY + "\n# Edited while the command was running.\n"

    def concurrent_edit(path: Path, original: bytes, replacement: bytes) -> None:
        path.write_text(edited, encoding="utf-8")
        replace_file(path, original, replacement)

    monkeypatch.setattr(extract, "replace_file", concurrent_edit)
    status, _, error = run_cli(capsys, "--config", str(path), *_COMMAND, "--write")

    assert status == 2
    assert "changed in the meantime" in error
    assert path.read_text("utf-8") == edited
    assert not (tmp_path / _TARGET).exists()


def test_a_tie_keeps_both_grants_explicit_and_preserves_yaml_encoding(
    tmp_path: Path,
) -> None:
    path = tmp_path / "smelt.yml"
    policy = (
        _POLICY.partition("  cross_feature:")[0]
        + """\
  cross_feature:
    allow:
      orders.use: [items.api]
      cart.tasks: [orders.api]
"""
    )
    path.write_bytes(policy.replace("\n", "\r\n").encode("utf-8-sig"))

    assert main(["--config", str(path), *_COMMAND, "--write"]) == 0

    body = (tmp_path / _TARGET).read_text("utf-8")
    assert "between features" not in body
    assert "allow orders.use -> items.api" in body
    assert "allow cart.tasks -> orders.api" in body
    replaced = path.read_bytes()
    assert replaced.startswith(b"\xef\xbb\xbf")
    assert b"\n" not in replaced.replace(b"\r\n", b"")
    assert len(load_config(path).config.architecture.cross_feature.allow) == 2


def test_long_target_lists_wrap_at_commas_and_reload_without_lost_edges(
    tmp_path: Path,
) -> None:
    path = tmp_path / "smelt.yml"
    targets = [f"department_{index:02}.api" for index in range(24)]
    policy = _POLICY.partition("  cross_feature:")[0]
    policy += (
        "  cross_feature:\n    allow:\n      orders.use: [" + ", ".join(targets) + "]\n"
    )
    path.write_text(policy, encoding="utf-8")

    assert main(["--config", str(path), *_COMMAND, "--write"]) == 0

    text = (tmp_path / _TARGET).read_text("utf-8")
    assert ",\n              department_" in text
    assert max(map(len, text.splitlines())) <= 100
    assert len(load_config(path).config.architecture.cross_feature.allow) == len(
        targets
    )


@pytest.mark.parametrize(
    ("replacement", "reason"),
    [
        ("cross_feature: {default: allow}", "global cross-feature"),
        ("cross_feature: {allow: ['use -> api']}", "global cross-feature"),
        (
            "cross_feature: {allow: {a.use: [b.api, b.api]}}",
            "change the effective policy",
        ),
        ("feature_paths: {api: public}", "custom feature path"),
        ("third_party: {use: {deny: [attrs]}}", "deny list"),
    ],
)
def test_inexact_conversions_are_rejected_before_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], replacement: str, reason: str
) -> None:
    policy = _POLICY.partition("  cross_feature:")[0] + f"  {replacement}\n"
    write_project(tmp_path, {"smelt.yml": policy})
    path = tmp_path / "smelt.yml"

    status, _, error = run_cli(capsys, "--config", str(path), *_COMMAND, "--write")

    assert status == 2
    assert reason in error
    assert path.read_text("utf-8") == policy
    assert not (tmp_path / _TARGET).exists()
