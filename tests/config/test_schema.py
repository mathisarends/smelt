import pytest

from smelt.config.schema import (
    SCHEMA_ID,
    config_json_schema,
    schema_url,
    update_schema_url,
)


def test_a_release_names_the_schema_published_with_its_tag() -> None:
    assert schema_url("0.23.0") == (
        "https://raw.githubusercontent.com/mathisarends/smelt/v0.23.0/smelt.schema.json"
    )


@pytest.mark.parametrize("version", ["0.23.0.dev1", "0.23.0+local", "0.0"])
def test_other_builds_name_the_main_branch_schema(version: str) -> None:
    assert schema_url(version) == SCHEMA_ID


def test_the_schema_identifies_itself_by_the_main_branch_url() -> None:
    assert config_json_schema()["$id"] == SCHEMA_ID


def test_a_modeline_moves_to_the_schema_of_the_installed_release() -> None:
    policy = "# yaml-language-server: $schema={}\nversion: 3\n"
    outdated = policy.format(schema_url("0.23.0"))
    assert update_schema_url(outdated, "0.25.0") == policy.format(schema_url("0.25.0"))


@pytest.mark.parametrize(
    "location", [SCHEMA_ID, ".smelt.schema.json", "https://example.com/v0.23.0.json"]
)
def test_other_schema_locations_stay_as_written(location: str) -> None:
    policy = f"# yaml-language-server: $schema={location}\nversion: 3\n"
    assert update_schema_url(policy, "0.25.0") == policy
