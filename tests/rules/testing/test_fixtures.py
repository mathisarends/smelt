from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project


def test_fixtures_compare_registered_names_in_the_nearest_conftest(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/conftest.py": "import pytest\n@pytest.fixture\ndef engine(): ...\n",
            "tests/nested/conftest.py": """
                from pytest import fixture as setup

                @setup(name="engine")
                def scoped(): ...
                """,
            "tests/nested/test_replaces.py": """
                import pytest

                @pytest.fixture(name="engine")
                def actual_engine(): ...
                """,
            "tests/test_extends.py": "import pytest\n@pytest.fixture\ndef engine(engine): ...\n",
            "tests/test_new_name.py": "import pytest\n@pytest.fixture(name='production')\ndef engine(): ...\n",
            "tests/test_unknown_name.py": "import pytest\n@pytest.fixture(name=RESOLVED)\ndef engine(): ...\n",
        },
    )
    found = violations(root, CheckOptions(select=("tests/fixture-shadowing",)))
    assert codes_at(found) == [
        ("tests/fixture-shadowing", "tests/nested/test_replaces.py", 4)
    ]
    assert found[0].expected == {
        "fixture": "engine",
        "conftest": "tests/nested/conftest.py",
        "conftest_line": 4,
    }
