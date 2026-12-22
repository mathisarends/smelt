from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 3\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=("pydantic/prefer-secret-type",))


def _project(tmp_path: Path, source: str, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/settings.py": source},
    )


@pytest.mark.parametrize(
    "annotation",
    [
        "str",
        "bytes | None",
        '"str | None"',
        "Optional[str]",
        'Annotated[str, "credential"]',
        "SecretStr | str",
    ],
)
def test_secret_settings_fields_accepting_plaintext_are_reviewed(
    tmp_path: Path, annotation: str
) -> None:
    source = f"from pydantic_settings import BaseSettings as SettingsBase\nfrom pydantic import SecretStr\nfrom typing import Optional, Annotated\nclass Settings(SettingsBase):\n    api_key: {annotation}\n"
    root = _project(tmp_path, source)
    [finding] = violations(root, OPTIONS)
    assert (finding.code, finding.line) == ("pydantic/prefer-secret-type", 5)
    assert finding.expected is not None
    assert finding.expected["field"] == "api_key"
    assert (root / "app/settings.py").read_text() == source


@pytest.mark.parametrize(
    "field",
    [
        "secret_key",
        "app_key",
        "client_key",
        "encryption_key",
        "bridge_app_key",
        "storage_secret_key",
        "CLIENT_KEY",
    ],
)
@pytest.mark.parametrize("annotation", ["str", "str | None"])
def test_credential_keys_are_recognized_with_and_without_a_prefix(
    tmp_path: Path, field: str, annotation: str
) -> None:
    root = _project(
        tmp_path,
        "from pydantic_settings import BaseSettings\n"
        "class Settings(BaseSettings):\n"
        f"    {field}: {annotation} = Field(alias='VALUE')\n",
    )
    [finding] = violations(root, OPTIONS)
    assert finding.line == 3
    assert finding.expected is not None
    assert finding.expected["field"] == field


@pytest.mark.parametrize(
    "field",
    [
        "access_key: str",
        "storage_access_key: str",
        "key: str",
        "myapp_key: str",
        "app_key_id: str",
        "app_key: SecretStr",
        "client_key: SecretStr | None = None",
    ],
)
def test_identifiers_and_masked_credential_keys_stay_quiet(
    tmp_path: Path, field: str
) -> None:
    root = _project(
        tmp_path,
        "from pydantic import SecretStr\n"
        "from pydantic_settings import BaseSettings\n"
        f"class Settings(BaseSettings):\n    {field}\n",
    )
    assert violations(root, OPTIONS) == []


def test_same_file_subclasses_and_module_aliases_are_supported(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "import pydantic_settings as ps\nclass Common(ps.BaseSettings): pass\nclass Settings(Common):\n    database_password: str\n",
    )
    assert [(v.code, v.line) for v in violations(root, OPTIONS)] == [
        ("pydantic/prefer-secret-type", 4)
    ]


def test_secret_types_nonsecret_fields_unknown_types_and_other_models_are_preserved(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "from pydantic_settings import BaseSettings\nfrom pydantic import BaseModel, SecretStr, SecretBytes, Secret\nclass Settings(BaseSettings):\n    api_key: SecretStr\n    database_password: SecretStr | None = None\n    client_secret: SecretBytes\n    access_token: Secret[str]\n    public_key: str\n    token_count: int\n    api_key_name: str\n    private_key: CustomCredential\nclass User(BaseModel):\n    password: str\n",
    )
    assert violations(root, OPTIONS) == []


@pytest.mark.parametrize(
    "shadow",
    ["BaseSettings = custom", "str = custom", "def helper(BaseSettings): pass"],
)
def test_shadowed_bindings_are_not_guessed(tmp_path: Path, shadow: str) -> None:
    root = _project(
        tmp_path,
        f"from pydantic_settings import BaseSettings\n{shadow}\nclass Settings(BaseSettings):\n    password: str\n",
    )
    assert violations(root, OPTIONS) == []


def test_default_values_are_never_exposed_in_findings(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        'from pydantic_settings import BaseSettings\nclass Settings(BaseSettings):\n    password: str = "synthetic-credential-must-not-appear"\n',
    )
    [finding] = violations(root, OPTIONS)
    assert "synthetic-credential-must-not-appear" not in str(finding)


def test_opt_in_package_override_and_suppression(tmp_path: Path) -> None:
    source = "from pydantic_settings import BaseSettings\nclass Settings(BaseSettings):\n    password: str\n"
    root = _project(tmp_path, source)
    assert violations(root) == []
    _project(
        tmp_path, source, CONFIG + "rules: {pydantic/prefer-secret-type: warning}\n"
    )
    assert [v.code for v in violations(root)] == ["pydantic/prefer-secret-type"]
    _project(
        tmp_path,
        source,
        CONFIG
        + "overrides:\n  legacy: {match: app, rules: {pydantic/prefer-secret-type: off}}\n",
    )
    assert violations(root, OPTIONS) == []
    _project(
        tmp_path,
        source.replace(
            "password: str",
            "password: str  # smelt: ignore[pydantic/prefer-secret-type] -- Nonsecret protocol vocabulary.",
        ),
    )
    assert violations(root, OPTIONS) == []
