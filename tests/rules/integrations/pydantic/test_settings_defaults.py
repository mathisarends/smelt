from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 3\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=("pydantic/forbidden-settings-default",))


def _project(tmp_path: Path, source: str, **modules: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/settings.py": source,
            **{f"app/{name}.py": text for name, text in modules.items()},
        },
    )


def _field(declaration: str) -> str:
    return (
        "from typing import ClassVar\n"
        "from pydantic import Field\n"
        "from pydantic_settings import BaseSettings, SettingsConfigDict\n"
        "class Settings(BaseSettings):\n"
        f"    {declaration}\n"
    )


@pytest.mark.parametrize(
    ("declaration", "kind"),
    [
        ('url: str = "sqlite://"', "value"),
        ("url: str | None = None", "value"),
        ("sizes: list[int] = [1, 2]", "value"),
        ("size: int = 2 * LIMIT", "value"),
        ('secret: SecretStr = SecretStr("development")', "value"),
        ("sizes: list[int] = list()", "value"),
        ("size: int = Field(1, gt=0)", "value"),
        ("size: int = Field(default=1)", "value"),
        ("sizes: list[int] = Field(default_factory=list)", "factory"),
    ],
)
def test_reports_fields_with_a_fallback(
    tmp_path: Path, declaration: str, kind: str
) -> None:
    [finding] = violations(_project(tmp_path, _field(declaration)), OPTIONS)
    field = declaration.partition(":")[0]
    assert finding.severity is Severity.WARNING
    assert (finding.path, finding.line, finding.column) == ("app/settings.py", 5, 5)
    assert finding.message == f"settings field Settings.{field} declares a default"
    assert finding.expected == {
        "class": "Settings",
        "field": field,
        "default": kind,
        "automatic_rewrite": False,
    }


@pytest.mark.parametrize(
    "declaration",
    [
        "url: str",
        "size: int = Field(gt=0)",
        "size: int = Field(..., gt=0)",
        "size: int = Field(default=...)",
        "size: int = ...",
        "size: int = Field(*options)",
        "size: int = required(gt=0)",
        "size: int = RequiredField(gt=0)",
        'model_config: SettingsConfigDict = {"env_prefix": "APP_"}',
        'model_config = SettingsConfigDict(env_prefix="APP_")',
        "_cache: int = 0",
        "LIMIT: ClassVar[int] = 1",
        'LIMIT: "ClassVar[int]" = 1',
    ],
)
def test_keeps_required_and_unknown_fields(tmp_path: Path, declaration: str) -> None:
    assert violations(_project(tmp_path, _field(declaration)), OPTIONS) == []


def test_follows_project_bases_and_reexports(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        from app import config
        from app.config import EnvironmentSettings
        from .policies import RiskPolicy


        class ApiSettings(EnvironmentSettings):
            port: int = 80


        class RiskSettings(RiskPolicy, config.EnvironmentSettings):
            limit: int = 1


        class StagingSettings(ApiSettings):
            host: str = "staging"
        """,
        config="from app.base import EnvironmentSettings\n",
        base="import pydantic_settings as ps\nclass EnvironmentSettings(ps.BaseSettings):\n    pass\n",
        policies="from pydantic import BaseModel\nclass RiskPolicy(BaseModel):\n    share: int = 1\n",
    )
    assert [
        (item.path, item.line, item.message) for item in violations(root, OPTIONS)
    ] == [
        (
            "app/settings.py",
            7,
            "settings field ApiSettings.port declares a default",
        ),
        (
            "app/settings.py",
            11,
            "settings field RiskSettings.limit declares a default",
        ),
        (
            "app/settings.py",
            15,
            "settings field StagingSettings.host declares a default",
        ),
    ]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "from pydantic import BaseModel\nclass Settings(BaseModel):\n    port: int = 80\n",
            id="base-model",
        ),
        pytest.param(
            "from elsewhere import BaseSettings\nclass Settings(BaseSettings):\n    port: int = 80\n",
            id="unrelated-settings",
        ),
        pytest.param(
            "from pydantic_settings import BaseSettings\nBaseSettings = object\nclass Settings(BaseSettings):\n    port: int = 80\n",
            id="rebound-base",
        ),
        pytest.param(
            "from pydantic_settings import BaseSettings\nfrom other import *\nclass Settings(BaseSettings):\n    port: int = 80\n",
            id="wildcard-import",
        ),
        pytest.param(
            "class BaseSettings: ...\nclass Settings(BaseSettings):\n    port: int = 80\n",
            id="local-base",
        ),
    ],
)
def test_keeps_other_models_and_uncertain_bindings(tmp_path: Path, source: str) -> None:
    assert violations(_project(tmp_path, source), OPTIONS) == []


def test_default_values_are_never_exposed_in_findings(tmp_path: Path) -> None:
    root = _project(tmp_path, _field('password: str = "synthetic-credential"'))
    [finding] = violations(root, OPTIONS)
    assert "synthetic-credential" not in str(finding)


def test_settings_default_rule_is_opt_in_and_suppressible(tmp_path: Path) -> None:
    root = _project(tmp_path, _field("port: int = 80"))
    assert violations(root) == []
    (root / "smelt.yml").write_text(
        CONFIG + "rules: {pydantic/forbidden-settings-default: error}\n",
        encoding="utf-8",
    )
    assert [item.severity for item in violations(root)] == [Severity.ERROR]
    (root / "app/settings.py").write_text(
        _field(
            "port: int = 80  # smelt: ignore[pydantic/forbidden-settings-default] -- Same port everywhere."
        ),
        encoding="utf-8",
    )
    assert violations(root) == []
