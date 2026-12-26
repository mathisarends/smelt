from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app, other]}\n"
SELECT = CheckOptions(select=("complexity/excess-module-imports",))
IMPORTS = "from app.users.read import Read\nfrom app.users.write import Write\nfrom other.pay import Pay\n"


def test_siblings_do_not_hide_a_cross_package_dependency(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "",
        settings="rules: {complexity/excess-module-imports: {state: on, max: 1}}\n",
    )
    write_project(
        root,
        {
            "app/users/client.py": (
                "from .read import Read\n"
                "from app.users.write import Write\n"
                "from . import Read as Exported\n"
                "from .history import Record\n"
            ),
            "app/users/history/__init__.py": "Record = 1\n",
        },
    )
    assert violations(root, SELECT) == []
    with (root / "app/users/client.py").open("a", encoding="utf-8") as file:
        file.write("from other.pay import Pay\n")
    [finding] = violations(root, SELECT)
    assert finding.line == 4
    assert "2 project modules outside" in finding.message
    assert finding.expected is not None
    assert finding.expected["modules"] == ["app.users.history", "other.pay"]


def test_counts_across_packages_and_groups_evidence(tmp_path: Path) -> None:
    root = _project(tmp_path, IMPORTS)
    [finding] = violations(root)
    assert (finding.code, finding.path, finding.line) == (
        "complexity/excess-module-imports",
        "app/client.py",
        1,
    )
    assert finding.expected == {
        "max_module_imports": 2,
        "count": 3,
        "modules": ["app.users.read", "app.users.write", "other.pay"],
        "imports_by_package": {
            "app.users": ["app.users.read", "app.users.write"],
            "other": ["other.pay"],
        },
        "import_edges": [
            "app.client -> app.users.read",
            "app.client -> app.users.write",
            "app.client -> other.pay",
        ],
        "automatic_rewrite": False,
    }
    assert "api/excess-package-import-paths" in (finding.hint or "")
    assert (root / "app/client.py").read_text() == IMPORTS


def test_duplicate_symbols_aliases_and_external_imports_do_not_inflate_count(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "import os\nimport pydantic\nfrom app.users.read import Read, Extra\nfrom app.users.read import Read as Again\nimport app.users.read as reads\nfrom app.users.write import Write\n",
    )
    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    "caller",
    [
        "from app.users import read, write\nfrom other import pay\n",
        "from .users import read, write\nfrom other.pay import Pay\n",
        "import app.users.read, app.users.write\nimport other.pay\n",
    ],
)
def test_grouped_and_relative_module_imports_count_targets(
    tmp_path: Path, caller: str
) -> None:
    [finding] = violations(_project(tmp_path, caller), SELECT)
    assert finding.expected is not None
    assert finding.expected["count"] == 3
    assert finding.expected["modules"] == [
        "app.users.read",
        "app.users.write",
        "other.pay",
    ]


def test_reexports_count_at_the_facade_used_by_the_caller(tmp_path: Path) -> None:
    root = _project(
        tmp_path, "from app.users import Read, Write\nfrom other.pay import Pay\n"
    )
    assert violations(root, SELECT) == []
    (root / "smelt.yml").write_text(
        CONFIG + "rules: {complexity/excess-module-imports: {state: on, max: 1}}\n",
        encoding="utf-8",
    )
    [finding] = violations(root, SELECT)
    assert finding.expected is not None
    assert finding.expected["modules"] == ["app.users", "other.pay"]


@pytest.mark.parametrize(("policy", "count"), [("include", 1), ("ignore", 0)])
def test_type_checking_imports_follow_existing_policy(
    tmp_path: Path, policy: str, count: int
) -> None:
    root = _project(
        tmp_path,
        "from app.users.read import Read\nfrom app.users.write import Write\nfrom typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from other.pay import Pay\n",
        settings=f"rules: {{complexity/excess-module-imports: {{state: on, max: 2}}}}\narchitecture:\n  import_graph: {{type_checking: {policy}}}\n",
    )
    assert len(violations(root, SELECT)) == count


@pytest.mark.parametrize("exempt", [True, False])
def test_initializers_and_composition_roots_have_configurable_exemptions(
    tmp_path: Path, exempt: bool
) -> None:
    settings = "rules: {complexity/excess-module-imports: {state: on, max: 2}}\n"
    if not exempt:
        settings += "style: {module_import_exemptions: []}\n"
    settings += "architecture: {composition_root: [app.bootstrap]}\n"
    root = _project(tmp_path, "", settings=settings)
    write_project(root, {"app/__init__.py": IMPORTS, "app/bootstrap.py": IMPORTS})
    found = violations(root, SELECT)
    assert [finding.path for finding in found] == (
        [] if exempt else ["app/__init__.py", "app/bootstrap.py"]
    )


def test_closest_package_threshold_and_empty_exemption_override(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        IMPORTS,
        settings="""\
rules: {complexity/excess-module-imports: {state: on, max: 3}}
overrides:
  outer: {match: app, rules: {complexity/excess-module-imports: {max: 2}}}
  inner: {match: app.loose, rules: {complexity/excess-module-imports: {max: 3}}}
  facade: {match: app.loose, style: {module_import_exemptions: []}}
""",
    )
    write_project(
        root, {"app/loose/__init__.py": IMPORTS, "app/loose/client.py": IMPORTS}
    )
    [finding] = violations(root, SELECT)
    assert finding.path == "app/client.py"
    (root / "app/loose/__init__.py").write_text(
        IMPORTS + "import app.client\n", encoding="utf-8"
    )
    assert [finding.path for finding in violations(root, SELECT)] == [
        "app/client.py",
        "app/loose/__init__.py",
    ]


def test_contract_threshold_activates_only_the_configured_scope(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        IMPORTS,
        settings="overrides:\n  users: {match: app.users, rules: {complexity/excess-module-imports: {state: on, max: 0}}}\n",
    )
    write_project(root, {"app/users/client.py": "from other.pay import Pay\n"})
    [finding] = violations(root)
    assert finding.path == "app/users/client.py"


def test_rule_selection_uses_the_default_limit_and_zero_is_supported(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, IMPORTS, settings="")
    assert violations(root, SELECT) == []
    write_project(
        root,
        {
            "smelt.yml": CONFIG
            + "rules: {complexity/excess-module-imports: {state: on, max: 0}}\n"
        },
    )
    [finding] = violations(root)
    assert finding.expected is not None
    assert finding.expected["max_module_imports"] == 0
    assert (
        violations(root, CheckOptions(ignore=("complexity/excess-module-imports",)))
        == []
    )


def test_off_override_suppression_and_tests_are_respected(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        IMPORTS,
        settings="""\
rules: {complexity/excess-module-imports: {state: on, max: 2}}
overrides:
  quiet: {match: app.quiet, rules: {complexity/excess-module-imports: off}}
""",
    )
    write_project(
        root,
        {
            "app/quiet/__init__.py": "",
            "app/quiet/client.py": IMPORTS,
            "app/intentional.py": IMPORTS.replace(
                "from app.users.read import Read",
                "from app.users.read import Read  # smelt: ignore[complexity/excess-module-imports] -- deliberate coordinator",
            ),
            "tests/test_client.py": IMPORTS,
        },
    )
    [finding] = violations(root)
    assert finding.path == "app/client.py"


def test_imported_submodules_count_as_modules_but_exported_values_do_not(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "from app.users import read_api, write_api\nfrom other.pay import Pay\n",
    )
    write_project(
        root,
        {
            "app/users/__init__.py": "from .read import Read as read_api\nfrom .write import Write as write_api\n",
        },
    )
    assert violations(root, SELECT) == []
    write_project(
        root,
        {
            "app/users/__init__.py": "",
            "app/users/read_api.py": "",
            "app/users/write_api.py": "",
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.expected is not None
    assert finding.expected["modules"] == [
        "app.users.read_api",
        "app.users.write_api",
        "other.pay",
    ]


@pytest.mark.parametrize(
    "settings",
    [
        "rules: {complexity/excess-module-imports: {state: on, max: -1}}",
        "overrides: {bad: {match: app, rules: {complexity/excess-module-imports: {max: -1}}}}",
        "style: {module_import_exemptions: [unknown]}",
    ],
)
def test_rejects_invalid_policy(tmp_path: Path, settings: str) -> None:
    with pytest.raises(ConfigError):
        violations(_project(tmp_path, "", settings=settings), SELECT)


def _project(
    tmp_path: Path,
    caller: str,
    *,
    settings: str = "rules: {complexity/excess-module-imports: {state: on, max: 2}}\n",
) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG + settings,
            "app/__init__.py": "",
            "app/client.py": caller,
            "app/users/__init__.py": "from .read import Read as Read\nfrom .write import Write as Write\n",
            "app/users/read.py": "Read = 1\nExtra = 2\n",
            "app/users/write.py": "Write = 1\n",
            "other/__init__.py": "",
            "other/pay.py": "Pay = 1\n",
        },
    )


@pytest.mark.parametrize("exempt", [True, False])
def test_wiring_exemption_is_explicit_and_scoped(tmp_path: Path, exempt: bool) -> None:
    settings = (
        "rules: {complexity/excess-module-imports: {state: on, max: 2}}\n"
        "architecture: {wiring: [app.providers]}\n"
    )
    if exempt:
        settings += "style: {module_import_exemptions: [wiring]}\n"
    root = _project(tmp_path, IMPORTS, settings=settings)
    write_project(root, {"app/providers.py": IMPORTS})
    paths = [item.path for item in violations(root, SELECT)]
    assert paths == (
        ["app/client.py"] if exempt else ["app/client.py", "app/providers.py"]
    )
