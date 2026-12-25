import pytest

from smelt.config.schema import (
    SCHEMA_ID,
    config_json_schema,
    schema_url,
    update_schema_url,
)


@pytest.mark.parametrize(
    ("version", "path"),
    [
        ("0.23.0", "smelt.schema.json"),
        ("0.35.0", "smelt.schema.json"),
        ("1.0.0", "docs/schema/smelt.schema.json"),
    ],
)
def test_a_release_names_the_schema_published_with_its_tag(
    version: str, path: str
) -> None:
    assert (
        schema_url(version)
        == f"https://raw.githubusercontent.com/mathisarends/smelt/v{version}/{path}"
    )


@pytest.mark.parametrize("version", ["0.23.0.dev1", "0.23.0+local", "0.0"])
def test_other_builds_name_the_main_branch_schema(version: str) -> None:
    assert schema_url(version) == SCHEMA_ID


def test_the_schema_identifies_itself_by_the_main_branch_url() -> None:
    assert config_json_schema()["$id"] == SCHEMA_ID


def test_a_modeline_moves_to_the_schema_of_the_installed_release() -> None:
    policy = "# yaml-language-server: $schema={}\nversion: 5\n"
    outdated = policy.format(schema_url("0.23.0"))
    current = update_schema_url(outdated, "1.0.0")
    assert current == policy.format(schema_url("1.0.0"))
    assert update_schema_url(current, "1.1.0") == policy.format(schema_url("1.1.0"))


def test_a_legacy_main_modeline_keeps_tracking_main() -> None:
    prefix = "# yaml-language-server: $schema="
    old = (
        prefix
        + "https://raw.githubusercontent.com/mathisarends/smelt/main/smelt.schema.json"
    )
    assert update_schema_url(old, "1.0.0") == prefix + SCHEMA_ID


@pytest.mark.parametrize(
    "location", [SCHEMA_ID, ".smelt.schema.json", "https://example.com/v0.23.0.json"]
)
def test_other_schema_locations_stay_as_written(location: str) -> None:
    policy = f"# yaml-language-server: $schema={location}\nversion: 5\n"
    assert update_schema_url(policy, "0.25.0") == policy
