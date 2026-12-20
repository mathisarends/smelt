from pathlib import Path

import pytest

from smelt.cli import main
from smelt.config.errors import ConfigError
from smelt.engine.check import CheckOptions
from tests.helpers import check, codes_at, violations, write_project

_POLICY = """
version: 4
project: {root_packages: [app]}
extensions: [.smelt/rules/*.py]
architecture:
  layer_root: app
  layers:
    presentation: {may_depend_on: [application]}
    application: {may_depend_on: []}
rules:
  project/comment-language: hint
  project/generic-name: warning
  project/commit: error
  project/handler: warning
  project/presentation: error
"""

_DECLARATIONS = """
from smelt.rules import calls, classes, comments, forbid, packages, require

forbid("project/comment-language", comments.containing_words("just", "obviously"), hint="Explain why.")
forbid("project/generic-name", classes.name_ends_with("Helper", "Manager"), hint="Name the responsibility.")
forbid("project/commit", calls.to("db.commit").in_layer("application"), hint="Use the unit of work.")
require("project/handler", classes.name_ends_with("Handler").method("handle").is_async(), hint="Define async def handle.")
require("project/presentation", packages.in_layer("presentation").files("router.py", "mapper.py", "schemas.py"), hint="Complete the presentation package.")
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY,
            ".smelt/rules/local.py": _DECLARATIONS,
            ".smelt/other.py": "raise AssertionError()",
            "app/__init__.py": "",
            "app/application/__init__.py": "",
            "app/application/service.py": """
            from db import commit as save
            # Just do this.
            class OrderManager: pass
            class BadHandler:
                def handle(self): pass
            save()
        """,
            "app/application/valid.py": """
            import db
            # adjustment, just_in_time
            text = "# obviously"
            class OrderHandler:
                async def handle(self): pass
            def function(db):
                db.commit()
        """,
            "app/presentation/__init__.py": "",
            "app/presentation/router.py": "import db\ndb.commit()\n",
            "app/presentation/schemas.py": "",
        },
    )


def test_static_selectors_use_source_facts(project: Path) -> None:
    service = "app/application/service.py"
    found = violations(project)
    assert sorted(codes_at(found)) == [
        ("project/comment-language", service, 2),
        ("project/commit", service, 6),
        ("project/generic-name", service, 3),
        ("project/handler", service, 4),
        ("project/presentation", "app/presentation/__init__.py", 1),
    ]
    assert {v.severity.value for v in found} == {"hint", "warning", "error"}


def test_package_requirement_uses_direct_source_files(project: Path) -> None:
    write_project(project, {"app/presentation/mapper.py": ""})
    options = CheckOptions(select=("project/presentation",))
    assert violations(project, options) == []


def test_project_rule_selection_and_hash(project: Path) -> None:
    options = CheckOptions(select=("project/commit",))
    before = check(project, options)
    assert [v.code for v in before.report.violations] == ["project/commit"]
    write_project(
        project,
        {".smelt/rules/local.py": _DECLARATIONS.replace("db.commit", "db.rollback")},
    )
    after = check(project, options)
    assert not after.report.violations
    assert before.report.coverage is not None
    assert after.report.coverage is not None
    assert before.report.coverage["policy_hash"] != after.report.coverage["policy_hash"]


def test_explain_and_context_use_the_project_catalog(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)
    assert main(["explain", "project/commit"]) == 0
    assert "Use the unit of work." in capsys.readouterr().out
    assert main(["context", "app/application/service.py", "--guide"]) == 0
    assert "Use the unit of work." in capsys.readouterr().out
    assert main(["context", "app/presentation/router.py", "--guide"]) == 0
    assert "Use the unit of work." not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        pytest.param("import os", "static forbid/require", id="no-imports"),
        pytest.param(
            "forbid('project/x', comments.containing_words(word), hint='Explain.')",
            "string literal",
            id="literal-only",
        ),
        pytest.param(
            "require('project/x', comments.containing_words('one'), hint='Explain.')",
            "invalid require",
            id="incompatible-selector",
        ),
        pytest.param(
            "forbid('api/x', classes.named('Bad'), hint='Name it.')",
            "project/forbidden-name",
            id="reserved-code",
        ),
        pytest.param(
            "forbid('project/commit', classes.named('Bad'), hint='Name it.')",
            "duplicate rule",
            id="duplicate-id",
        ),
        pytest.param(
            "forbid('project/x', classes.named('Bad').in_layer('missing'), hint='Name it.')",
            "unknown architecture layer",
            id="layer-typo",
        ),
    ],
)
def test_invalid_declarations_fail_closed(
    project: Path, declaration: str, expected: str
) -> None:
    write_project(project, {".smelt/rules/local.py": _DECLARATIONS + declaration})
    with pytest.raises(ConfigError, match=expected):
        check(project)


def test_extension_is_never_executed(project: Path) -> None:
    marker = project / "executed"
    write_project(
        project, {".smelt/rules/local.py": f"open({str(marker)!r}, 'w').close()"}
    )
    with pytest.raises(ConfigError, match=r"local\.py:1"):
        check(project)
    assert not marker.exists()


def test_explicit_loading_and_activation_are_separate(tmp_path: Path) -> None:
    config = "version: 4\nproject: {root_packages: [app]}\n"
    extension = ".smelt/names.py"
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            extension: "raise RuntimeError()",
            "app/__init__.py": "class Helper: pass\n",
        },
    )
    assert not violations(tmp_path)
    write_project(
        tmp_path,
        {
            "smelt.yml": config + "extensions: [.smelt/names.py]\n",
            extension: """
            from smelt.rules import classes, forbid
            forbid("project/name", classes.named("Helper"), hint="Choose a specific name.")
        """,
        },
    )
    assert not violations(tmp_path)
    assert codes_at(violations(tmp_path, CheckOptions(select=("project/name",)))) == [
        ("project/name", "app/__init__.py", 1)
    ]


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        pytest.param(".smelt/missing/*.py", "no rule files matched", id="empty-glob"),
        pytest.param(".smelt/../other.py", "expected .smelt", id="outside"),
        pytest.param(
            ".smelt/rules/*.py, .smelt/rules/local.py",
            "duplicate extension",
            id="overlap",
        ),
    ],
)
def test_invalid_extension_path(project: Path, pattern: str, expected: str) -> None:
    write_project(project, {"smelt.yml": _POLICY.replace(".smelt/rules/*.py", pattern)})
    with pytest.raises(ConfigError, match=expected):
        check(project)
