from __future__ import annotations

import hashlib
import json
from importlib.resources import files
from typing import TYPE_CHECKING

import pytest

import smelt
from smelt.cli.parser import ParseError, build_parser
from tests.cli.conftest import imported_modules, run_cli

if TYPE_CHECKING:
    from pathlib import Path


class TestCommands:
    def test_help_shows_how_to_discover_and_verify_a_rule(self) -> None:
        help_text = build_parser().format_help()
        assert "smelt explain FAMILY" in help_text
        assert "smelt check --select RULE" in help_text
        assert "smelt context PATH [PATH ...]" in help_text
        assert "smelt check --staged" in help_text
        assert len(help_text.split()) < 180

    @pytest.mark.parametrize(
        "command",
        [pytest.param([], id="smelt"), pytest.param(["context"], id="context")],
    )
    def test_help_starts_without_configuration_libraries(
        self, tmp_path: Path, command: list[str]
    ) -> None:
        modules = imported_modules(tmp_path, *command, "--help")

        assert "smelt.cli.parser" in modules
        assert modules.isdisjoint(
            {"importlib.metadata", "pydantic", "yaml", "smelt.rules.registry"}
        )

    def test_version_names_the_installed_release(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as stopped:
            run_cli(capsys, "--version")

        assert stopped.value.code == 0
        assert capsys.readouterr().out == f"smelt {smelt.__version__}\n"

    @pytest.mark.parametrize(
        "argv",
        [
            pytest.param(["check"], id="check"),
            pytest.param(["version"], id="version"),
            pytest.param(["policy", "sync"], id="policy-sync"),
            pytest.param(["extensions", "build"], id="extensions-build"),
            pytest.param(["extensions", "sync"], id="extensions-sync"),
            pytest.param(["extensions", "check"], id="extensions-check"),
            pytest.param(["policy", "show"], id="policy-show"),
            pytest.param(["policy", "check"], id="policy-check"),
            pytest.param(["explain", "layout/definition-order"], id="explain"),
            pytest.param(["rules"], id="rules"),
            pytest.param(["context", "app"], id="context"),
            pytest.param(["init"], id="init"),
            pytest.param(["debt"], id="debt"),
            pytest.param(["config", "show"], id="config-show"),
            pytest.param(["config", "migrate"], id="config-migrate"),
            pytest.param(["config", "schema"], id="config-schema"),
            pytest.param(["skill", "install"], id="skill-install"),
        ],
    )
    def test_every_command_dispatches_to_a_handler(self, argv: list[str]) -> None:
        args = build_parser().parse_args(argv)

        assert callable(args.handler)

    def test_config_after_a_subcommand_selects_the_policy_file(self) -> None:
        parser = build_parser()

        assert parser.parse_args(["check", "--config", "x.yml"]).config == "x.yml"
        assert (
            parser.parse_args(["config", "show", "--config", "x.yml"]).config == "x.yml"
        )

    def test_a_subcommand_keeps_the_config_given_before_it(self) -> None:
        args = build_parser().parse_args(["--config", "root.yml", "check"])

        assert args.config == "root.yml"

    def test_repeated_selectors_accumulate(self) -> None:
        parser = build_parser()

        args = parser.parse_args(
            [
                *("check", "--select", "typing,layout", "--ignore", "idioms"),
                *("--select=modeling", "--ignore=api,tests"),
            ]
        )
        assert args.select == ["typing,layout", "modeling"]
        assert args.ignore == ["idioms", "api,tests"]

        later = parser.parse_args(["check"])
        assert (later.select, later.ignore) == ([], [])


class TestParseError:
    def test_an_invalid_choice_names_the_option_and_value(self) -> None:
        with pytest.raises(ParseError) as caught:
            build_parser().parse_args(["check", "--format", "sometimes"])

        assert (caught.value.option, caught.value.value) == ("--format", "sometimes")

    @pytest.mark.parametrize("name", ["chek", "verify"])
    def test_an_unknown_command_is_an_invalid_choice(self, name: str) -> None:
        with pytest.raises(ParseError) as caught:
            build_parser().parse_args([name])

        assert (caught.value.option, caught.value.value) == ("COMMAND", name)

    def test_other_errors_keep_only_the_message(self) -> None:
        with pytest.raises(
            ParseError, match="unrecognized arguments: --bogus"
        ) as caught:
            build_parser().parse_args(["check", "--bogus"])

        assert (caught.value.option, caught.value.value) == (None, None)


def test_version_identifies_the_selected_binary_and_bundled_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    binary = tmp_path / "checker"
    binary.write_bytes(b"first build")
    monkeypatch.setenv("SMELT_NATIVE_CLIENT", str(binary))
    code, out, _ = run_cli(capsys, "version", "--format", "json")
    assert code == 0
    info = json.loads(out)
    assert info["version"] == smelt.__version__
    assert info["native_sha256"] == hashlib.sha256(b"first build").hexdigest()
    bundled = files("smelt")
    for key, path in (("policy", "policy/base.yml"), ("catalog", "rules/catalog.json")):
        text = bundled.joinpath(path).read_text(encoding="utf-8")
        assert info[f"{key}_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    binary.write_bytes(b"second build")
    code, out, _ = run_cli(capsys, "version")
    assert code == 0
    assert hashlib.sha256(b"second build").hexdigest() in out
    assert info["policy_sha256"] in out
