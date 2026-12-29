from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, parse_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

MINIMAL = {"version": 5, "project": {"root_packages": ["app"]}}


def _with(**sections: object) -> dict[str, object]:
    return {**MINIMAL, **sections}


class TestParsing:
    def test_redundant_layer_bindings_point_to_the_nearest_parent(self) -> None:
        _, warnings = parse_config(
            _with(
                architecture={
                    "layers": {"adapters": [], "values": []},
                    "layer_modules": {
                        "adapters": [
                            "app.api.routes",
                            "app.api",
                            "app.api.types.codec",
                        ],
                        "values": ["app.api.types"],
                    },
                }
            )
        )

        [warning] = warnings
        assert warning.path == "architecture.layer_modules.adapters[0]"
        assert 'inherits "adapters" from "app.api"' in warning.message

    def test_conflicting_layer_bindings_are_config_errors(self) -> None:
        with pytest.raises(ConfigError, match='also maps to layer "values"') as caught:
            parse_config(
                _with(
                    architecture={
                        "layers": {"adapters": [], "values": []},
                        "layer_modules": {
                            "adapters": ["app.api"],
                            "values": ["app.api"],
                        },
                    }
                )
            )

        assert "architecture.layer_modules.values[0]" in str(caught.value)

    def test_reasoned_exclusions_reject_empty_reasons_at_public_locations(self) -> None:
        with pytest.raises(ConfigError) as caught:
            parse_config(
                _with(
                    project={
                        "root_packages": ["app"],
                        "exclude": [{"path": "generated/**", "reason": " "}],
                    }
                )
            )

        assert [issue.path for issue in caught.value.issues] == [
            "project.exclude[0].reason"
        ]

    def test_allowance_errors_use_public_yaml_paths(self) -> None:
        raw = _with(
            architecture={
                "layers": {"domain": []},
                "root_paths": {"domain": "domain"},
                "cross_feature": {"allow": [{"source": "a.domain", "to": "b.domain"}]},
            }
        )

        with pytest.raises(ConfigError) as caught:
            parse_config(raw)

        errors = [str(issue) for issue in caught.value.issues]
        assert (
            "architecture.cross_feature.allow[0].from: required key is missing"
            in errors
        )
        assert (
            'architecture.cross_feature.allow[0].source: unknown key "source"' in errors
        )
        assert not any(
            "function-after" in error or ".str:" in error for error in errors
        )

    def test_version_is_required(self) -> None:
        with pytest.raises(ConfigError, match="version: 5` is required"):
            parse_config({"project": {"root_packages": ["app"]}})

    def test_unknown_key_suggests_known_key(self) -> None:
        raw = _with(architecture={"layerz": {}})

        with pytest.raises(
            ConfigError,
            match=r'architecture.layerz: unknown key "layerz" \(did you mean "layers"\?\)',
        ):
            parse_config(raw)

    def test_inline_layer_settings_require_migration(self) -> None:
        raw = _with(architecture={"layers": {"domain": {"root_path": "domain"}}})

        with pytest.raises(
            ConfigError, match=r"architecture.layers.domain: .*smelt config migrate"
        ):
            parse_config(raw)

    def test_rejects_malformed_rule_key(self) -> None:
        with pytest.raises(ConfigError, match='"Layer Boundary" is not a rule name'):
            parse_config(_with(rules={"Layer Boundary": "off"}))

    @pytest.mark.parametrize(
        ("mirror", "message"),
        [
            ("{path}/test_{name}.py", "unknown placeholders: {name}"),
            ("{path}/test.py", 'needs one "{module}"'),
            ("/{path}/test_{module}.py", "must be relative"),
        ],
    )
    def test_rejects_malformed_mirror_pattern(self, mirror: str, message: str) -> None:
        with pytest.raises(ConfigError, match=re.escape(message)):
            parse_config(_with(tests={"mirror": mirror}))


class TestRootPackages:
    @pytest.mark.parametrize(
        ("source_root", "metadata"),
        [
            ("src", ""),
            (".", "[tool.uv.build-backend]\nnamespace = true\n"),
            (".", '[tool.uv.build-backend]\nmodule-name = "space"\n'),
        ],
    )
    def test_discovers_namespace_packages(
        self, tmp_path: Path, source_root: str, metadata: str
    ) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": metadata,
                f"{source_root}/space/inner/__init__.py": "",
                f"{source_root}/loose/nested/script.py": "",
            },
        )

        config, _ = parse_config(
            {"version": 5, "project": {"source_roots": [source_root]}},
            root=tmp_path,
        )

        assert config.project.root_packages == ("space",)

    def test_flat_layout_keeps_undeclared_namespaces_out(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {"app/__init__.py": "", "deploy/inner/__init__.py": ""},
        )

        config, _ = parse_config({"version": 5, "project": {}}, root=tmp_path)

        assert config.project.root_packages == ("app",)

    def test_discovered_from_source_roots(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "backend/src/backend/__init__.py": "",
                "libs/agent/src/agent/__init__.py": "",
                "backend/src/tests/test_x.py": "",
            },
        )
        raw = {
            "version": 5,
            "project": {"source_roots": ["backend/src", "libs/agent/src"]},
        }

        config, _ = parse_config(raw, root=tmp_path)

        assert config.project.root_packages == ("backend", "agent")

    def test_explicit_root_packages_win(self, tmp_path: Path) -> None:
        write_project(tmp_path, {"app/__init__.py": "", "other/__init__.py": ""})

        config, _ = parse_config(MINIMAL, root=tmp_path)

        assert config.project.root_packages == ("app",)

    def test_error_when_nothing_is_found(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="no packages found under source_roots"):
            parse_config({"version": 5, "project": {}}, root=tmp_path)


class TestThirdPartyPolicy:
    def test_short_form_expands_to_default(self) -> None:
        raw = _with(
            architecture={
                "layers": {"domain": []},
                "root_paths": {"domain": "domain"},
                "third_party": {"domain": "deny"},
            }
        )

        config, _ = parse_config(raw)

        policy = config.architecture.layers["domain"].third_party
        assert (policy.default, policy.allow, policy.deny) == ("deny", (), ())

    def test_default_is_allow(self) -> None:
        config, _ = parse_config(
            _with(
                architecture={
                    "layers": {"domain": []},
                    "root_paths": {"domain": "domain"},
                }
            )
        )

        assert config.architecture.layers["domain"].third_party.default == "allow"

    def test_allow_list_requires_default_deny(self) -> None:
        raw = _with(
            architecture={
                "layers": {"domain": []},
                "root_paths": {"domain": "domain"},
                "third_party": {"domain": {"allow": ["x"]}},
            }
        )

        with pytest.raises(
            ConfigError, match="`allow` is only valid with `default: deny`"
        ):
            parse_config(raw)

    def test_deny_list_requires_default_allow(self) -> None:
        raw = _with(
            architecture={
                "layers": {"domain": []},
                "root_paths": {"domain": "domain"},
                "third_party": {"domain": {"default": "deny", "deny": ["x"]}},
            }
        )

        with pytest.raises(
            ConfigError, match="`deny` is only valid with `default: allow`"
        ):
            parse_config(raw)


class TestFeatures:
    def test_requires_exactly_one_of_root_or_pattern(self) -> None:
        raw = _with(
            architecture={
                "features": {"root": "app.features", "pattern": "app.{feature}"}
            }
        )

        with pytest.raises(ConfigError, match="exactly one of `root` or `pattern`"):
            parse_config(raw)

    def test_pattern_needs_placeholder(self) -> None:
        with pytest.raises(
            ConfigError, match='must end with a "\\{feature\\}" segment'
        ):
            parse_config(_with(architecture={"features": {"pattern": "app.features"}}))
