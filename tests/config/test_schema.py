import pytest

from smelt.config.schema import SCHEMA_ID, config_json_schema, schema_url


def test_a_release_names_the_schema_published_with_its_tag() -> None:
    assert schema_url("0.23.0") == (
        "https://raw.githubusercontent.com/mathisarends/smelt/v0.23.0/smelt.schema.json"
    )


@pytest.mark.parametrize("version", ["0.23.0.dev1", "0.23.0+local", "0.0"])
def test_other_builds_name_the_main_branch_schema(version: str) -> None:
    assert schema_url(version) == SCHEMA_ID


def test_the_schema_identifies_itself_by_the_main_branch_url() -> None:
    assert config_json_schema()["$id"] == SCHEMA_ID
