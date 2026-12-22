from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import MEMBER_BOUNDARIES, codes_at, violations, write_project

_RULE = "pydantic/prefer-settings"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
_SETTINGS = """\
    from pydantic_settings import BaseSettings
    class ServerSettings(BaseSettings):
        host: str
    """


def _project(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/server/__init__.py": "",
            "app/server/settings.py": _SETTINGS,
            "app/worker/__init__.py": "",
            "app/worker/main.py": source,
        },
    )


@pytest.mark.parametrize(
    ("source", "form"),
    [
        ('import os\nport = os.getenv("PORT", "8000")', "os.getenv"),
        ('import os as system\nport = system.getenv(key="PORT")', "os.getenv"),
        ('from os import getenv as read\nport = read("PORT")', "os.getenv"),
        ('import os\nport = os.environ.get("PORT")', "os.environ.get"),
        ('from os import environ as env\nport = env.get("PORT")', "os.environ.get"),
        ('import os\nport = os.environ["PORT"]', "os.environ[...]"),
        ('from os import environ\nport = environ["PORT"]', "os.environ[...]"),
    ],
)
def test_each_read_form_is_reported_through_imports(
    tmp_path: Path, source: str, form: str
) -> None:
    root = _project(tmp_path, source)
    assert violations(root) == []
    [finding] = violations(root, _SELECTED)
    assert codes_at([finding]) == [(_RULE, "app/worker/main.py", 2)]
    assert finding.expected == {"variable": "PORT", "form": form}


def test_reads_are_found_where_the_file_also_writes_the_environment(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        def start(prefix: str) -> None:
            import os
            os.environ["MODE"] = "worker"
            if os.getenv(f"{prefix}_PORT"):
                print(os.environ["HOST"])
        """,
    )
    found = violations(root, _SELECTED)
    assert codes_at(found) == [
        (_RULE, "app/worker/main.py", 4),
        (_RULE, "app/worker/main.py", 5),
    ]
    assert found[0].expected == {"variable": 'f"{prefix}_PORT"', "form": "os.getenv"}


def test_a_fallback_value_never_reaches_the_finding(tmp_path: Path) -> None:
    root = _project(tmp_path, 'import os\ntoken = os.getenv("TOKEN", "hunter2")')
    [finding] = violations(root, _SELECTED)
    assert "hunter2" not in repr(finding)


@pytest.mark.parametrize(
    "source",
    [
        'import os\nos.environ["PORT"] = "1"',
        'import os\ndel os.environ["PORT"]',
        'import os\nos.environ.setdefault("PORT", "1")',
        'import os\nos.environ.pop("PORT", None)',
        'import os\nfound = "PORT" in os.environ',
        'import os, subprocess\nsubprocess.run(["x"], env=os.environ)',
        'import os, subprocess\nsubprocess.run(["x"], env={**os.environ, "A": "1"})',
        "import os\ncopy = os.environ.copy()",
        'def port(environment):\n    return environment.get("PORT")',
        'import os\nos = fake\nport = os.getenv("PORT")',
        'from other import *\nimport os\nport = os.getenv("PORT")',
        'from . import os\nport = os.getenv("PORT")',
        'from other import environ\nport = environ["PORT"]',
    ],
)
def test_other_uses_of_the_environment_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)
    assert violations(root, _SELECTED) == []


def test_only_root_packages_that_import_pydantic_settings_are_reviewed(
    tmp_path: Path,
) -> None:
    read = 'import os\nport = os.getenv("PORT")\n'
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "packages/core/src/core/server.py": read,
            "services/api/src/api/server.py": read,
            "services/api/src/api/config/__init__.py": "",
            "services/api/src/api/config/settings.py": "import pydantic_settings\n",
        },
    )
    assert codes_at(violations(root, _SELECTED)) == [
        (_RULE, "services/api/src/api/server.py", 2),
    ]


def test_tests_may_read_the_environment(tmp_path: Path) -> None:
    root = _project(tmp_path, "")
    write_project(
        root,
        {
            "smelt.yml": "version: 4\nproject: {root_packages: [app], test_roots: [tests]}\n",
            "tests/test_worker.py": """\
                import os
                def test_port():
                    assert os.environ["PORT"]
                """,
        },
    )
    assert violations(root, _SELECTED) == []
