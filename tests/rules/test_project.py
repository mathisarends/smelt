from pathlib import Path

import pytest

from smelt.cli import main
from smelt.config import ConfigError
from smelt.engine.check import CheckOptions
from tests.helpers import check, codes_at, coverage_of, violations, write_project

_POLICY = """
version: 5
project: {root_packages: [app]}
extensions: [.smelt/rules/*.py]
architecture:
  layer_root: app
  layers:
    presentation: {may_depend_on: [application]}
    application: {may_depend_on: []}
rules:
  project/comment-language: on
  project/generic-name: on
  project/commit: on
  project/handler: on
  project/presentation: on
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
    assert check(project).report.failed


def test_package_requirement_uses_direct_source_files(project: Path) -> None:
    write_project(project, {"app/presentation/mapper.py": ""})
    options = CheckOptions(select=("project/presentation",))
    assert violations(project, options) == []


def test_member_scope_survives_selection_and_guides_planned_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = "project/member-name"
    hint = "Use an agent name."
    files = {
        "pyproject.toml": '[tool.uv.workspace]\nmembers = ["runtimes/*"]\n',
        "smelt.yml": """
            version: 5
            project: {workspace: uv}
            extensions: [.smelt/rules.py]
            rules: {project/member-name: on}
        """,
        ".smelt/rules.py": """
            from smelt.rules import classes, forbid
            forbid("project/member-name",
                   classes.named("Bad").in_member("runtimes/agent").in_layer("core"),
                   hint="Use an agent name.")
        """,
    }
    for package in ("agent", "agent_sdk"):
        member = f"runtimes/{package}"
        files[f"{member}/smelt.yml"] = (
            f"architecture:\n  layer_root: {package}\n  layers:\n"
            "    core: {may_depend_on: []}\n"
        )
        files[f"{member}/src/{package}/__init__.py"] = "class Bad: pass"
        files[f"{member}/src/{package}/core/__init__.py"] = "class Bad: pass"
    root = write_project(tmp_path, files)
    expected = [(code, "runtimes/agent/src/agent/core/__init__.py", 1)]
    assert codes_at(violations(root)) == expected
    assert codes_at(violations(root, CheckOptions(select=(code,)))) == expected
    monkeypatch.chdir(root)
    assert main(["context", "runtimes/agent/src/agent/core/new.py", "--guide"]) == 0
    assert hint in capsys.readouterr().out
    assert (
        main(["context", "runtimes/agent_sdk/src/agent_sdk/core/new.py", "--guide"])
        == 0
    )
    assert hint not in capsys.readouterr().out
    assert main(["explain", code]) == 0
    assert "runtimes/agent" in capsys.readouterr().out


def test_package_scopes_use_whole_segments(project: Path) -> None:
    write_project(
        project,
        {
            ".smelt/rules/local.py": _DECLARATIONS.replace(
                'comments.containing_words("just", "obviously")',
                'comments.containing_words("just").in_package("app.application")'
                '.excluding_package("app.application.legacy", "app.application.old")',
            ).replace(
                'packages.in_layer("presentation")',
                'packages.in_package("app.presentation")',
            ),
            "app/application/__init__.py": "# Just",
            "app/application/legacy/__init__.py": "# Just",
            "app/application/legacy/sub.py": "# Just",
            "app/application/old.py": "# Just",
            "app/application/legacy_api.py": "# Just",
            "app/application_api.py": "# Just",
        },
    )
    code = "project/comment-language"
    options = CheckOptions(select=(code, "project/presentation"))
    assert sorted(codes_at(violations(project, options))) == [
        (code, "app/application/__init__.py", 1),
        (code, "app/application/legacy_api.py", 1),
        (code, "app/application/service.py", 2),
        ("project/presentation", "app/presentation/__init__.py", 1),
    ]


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
    assert (
        coverage_of(before.report)["policy_hash"]
        != coverage_of(after.report)["policy_hash"]
    )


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
        pytest.param(
            "forbid('project/x', classes.named('Bad').in_member('missing'), hint='Fix.')",
            "unknown workspace member",
            id="unknown-member",
        ),
        pytest.param(
            "forbid('project/x', classes.named('Bad').in_package('a..b'), hint='Fix.')",
            "dotted package",
            id="invalid-package",
        ),
        pytest.param(
            "forbid('project/x', classes.named('Bad').in_package('a').in_package('b'), hint='Fix.')",
            "duplicate in_package",
            id="duplicate-package",
        ),
        pytest.param(
            "forbid('project/x', calls.to('db.commit').excluding_package(), hint='Fix.')",
            "excluding_package",
            id="empty-exclusion",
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
    config = "version: 5\nproject: {root_packages: [app]}\n"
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


_SCOPE_RULES = ".smelt/rules/scopes.py"


def _scoped_project(tmp_path: Path, selector: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/rules/*.py]
                architecture:
                  layer_root: app
                  layers:
                    core: {may_depend_on: []}
                    ui: {may_depend_on: [core]}
                rules: {project/names: on}
            """,
            _SCOPE_RULES: f"""
                from smelt.rules import classes, forbid, packages, require
                # The finding belongs to the declaration below.
                {selector}
            """,
            "app/__init__.py": "",
            "app/core/__init__.py": "",
            "app/core/legacy/__init__.py": "",
            "app/core/legacy/tool.py": "",
            "app/core_api.py": "",
            "app/ui/__init__.py": "",
        },
    )


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        pytest.param(
            '.in_package("app.cor")',
            "meta/unknown-project-rule-package",
            id="missing-package",
        ),
        pytest.param(
            '.in_package("app.core").excluding_package("app.core.old")',
            "meta/unused-project-rule-exclusion",
            id="missing-exclusion",
        ),
        pytest.param(
            '.in_package("app.core").excluding_package("app.core_api")',
            "meta/unused-project-rule-exclusion",
            id="sibling-exclusion",
        ),
        pytest.param(
            '.in_layer("ui").in_package("app.core")',
            "meta/empty-project-rule-scope",
            id="disjoint-layer",
        ),
        pytest.param(
            '.in_package("app.core").excluding_package("app.core")',
            "meta/empty-project-rule-scope",
            id="everything-excluded",
        ),
    ],
)
def test_scope_diagnostics_point_to_the_declaration(
    tmp_path: Path, scope: str, expected: str
) -> None:
    root = _scoped_project(
        tmp_path,
        f'forbid("project/names", classes.named("Bad"){scope}, hint="Rename.")',
    )
    [item] = violations(root)
    assert (item.code, item.path, item.line) == (expected, _SCOPE_RULES, 3)
    assert "project/names" in item.message
    assert item.hint
    assert codes_at(violations(root, CheckOptions(select=(expected,)))) == [
        (expected, _SCOPE_RULES, 3)
    ]


def test_scope_coverage_counts_eligible_sources_without_violations(
    tmp_path: Path,
) -> None:
    root = _scoped_project(
        tmp_path,
        'forbid("project/names", classes.named("Bad").in_layer("core")'
        '.in_package("app.core").excluding_package("app.core.legacy"), hint="Rename.")',
    )
    assert violations(root) == []


def test_only_the_redundant_exclusion_is_reported(tmp_path: Path) -> None:
    root = _scoped_project(
        tmp_path,
        'forbid("project/names", classes.named("Bad").in_package("app.core")'
        '.excluding_package("app.core.legacy.tool", "app.core.legacy"), hint="Rename.")',
    )
    [item] = violations(root)
    assert item.code == "meta/unused-project-rule-exclusion"
    assert "app.core.legacy.tool" in item.message


def test_package_requirement_needs_an_initializer_in_scope(tmp_path: Path) -> None:
    root = _scoped_project(
        tmp_path,
        'require("project/names", packages.in_package("app.core_api").files("api.py"), hint="Add api.py.")',
    )
    assert codes_at(violations(root)) == [
        ("meta/empty-project-rule-scope", _SCOPE_RULES, 3)
    ]


@pytest.mark.parametrize(
    "selector",
    [
        pytest.param('named("AgentHandler")', id="exact"),
        pytest.param('name_ends_with("Handler")', id="suffix"),
    ],
)
def test_required_classes_must_still_exist_in_scope(
    tmp_path: Path, selector: str
) -> None:
    root = _scoped_project(
        tmp_path,
        f'require("project/names", classes.{selector}.in_package("app.core")'
        '.excluding_package("app.core.legacy").method("handle").is_async(), hint="Handle.")',
    )
    valid = "class AgentHandler:\n    async def handle(self): pass"
    path = "app/core/service.py"
    write_project(
        root, {path: valid, "app/core/legacy/tool.py": valid, "app/ui/copy.py": valid}
    )
    assert violations(root) == []
    write_project(root, {path: "class AgentHandler: pass"})
    assert codes_at(violations(root)) == [("project/names", path, 1)]
    write_project(root, {path: "class AgentWorker: pass"})
    [item] = violations(root)
    code = "meta/empty-project-rule-target"
    assert (item.code, item.path, item.line) == (code, _SCOPE_RULES, 3)
    assert "Handler" in item.message
    assert "app.core" in item.message
    assert codes_at(violations(root, CheckOptions(select=(code,)))) == [
        (code, _SCOPE_RULES, 3)
    ]
    assert violations(root, CheckOptions(paths=(path,))) == []
    assert violations(root, CheckOptions(ignore=("project/names",))) == []


def test_one_nested_class_can_satisfy_alternative_names(tmp_path: Path) -> None:
    root = _scoped_project(
        tmp_path,
        'require("project/names", classes.named("Handler", "Worker").in_package("app.core")'
        '.method("handle").is_async(), hint="Handle.")',
    )
    write_project(
        root,
        {
            "app/core/tasks.py": "class Group:\n    class Worker:\n        async def handle(self): pass"
        },
    )
    assert violations(root) == []


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("", ["meta/empty-project-rule-scope"], id="empty-initializer"),
        pytest.param(
            '"""Old location."""\npass',
            ["meta/empty-project-rule-scope"],
            id="placeholder",
        ),
        pytest.param(
            "class Worker: pass", ["meta/empty-project-rule-target"], id="renamed"
        ),
        pytest.param(
            "class AgentHandler:\n    async def handle(self): pass", [], id="valid"
        ),
    ],
)
def test_member_requirement_cannot_follow_code_to_another_member(
    tmp_path: Path, body: str, *, expected: list[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["runtimes/*"]\n',
            "smelt.yml": """
                version: 5
                project: {workspace: uv}
                extensions: [.smelt/rules/*.py]
                rules: {project/handler: on}
            """,
            _SCOPE_RULES: """
                from smelt.rules import classes, require
                require("project/handler", classes.named("AgentHandler")
                        .in_member("runtimes/agent").method("handle").is_async(), hint="Handle.")
            """,
            "runtimes/agent/src/agent_runtime/__init__.py": body,
            "runtimes/agent/src/agent_runtime/adapters/__init__.py": "",
            "runtimes/next/src/next_runtime/handler.py": "class AgentHandler: pass",
            "runtimes/next/src/next_runtime/__init__.py": "",
        },
    )
    found = violations(root)
    assert codes_at(found) == [(code, _SCOPE_RULES, 2) for code in expected]
    for item in found:
        assert "runtimes/agent" in item.message


def test_member_layout_and_comments_can_check_marker_files(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["runtimes/*"]\n',
            "smelt.yml": """
                version: 5
                project: {workspace: uv}
                extensions: [.smelt/rules/*.py]
                rules: {project/layout: on, project/text: on}
            """,
            _SCOPE_RULES: """
                from smelt.rules import comments, forbid, packages, require
                require("project/layout", packages.in_member("runtimes/agent").files("api.py"), hint="Add api.")
                forbid("project/text", comments.containing_words("just").in_member("runtimes/agent"), hint="Explain.")
            """,
            "runtimes/agent/src/agent_runtime/__init__.py": "# Just a comment.",
        },
    )
    assert sorted(item.code for item in violations(root)) == [
        "project/layout",
        "project/text",
    ]


def test_scope_audit_respects_activation_and_limited_checks(tmp_path: Path) -> None:
    root = _scoped_project(
        tmp_path,
        'forbid("project/names", classes.named("Bad").in_package("app.old"), hint="Rename.")',
    )
    assert violations(root, CheckOptions(paths=("app/core/__init__.py",))) == []
    assert violations(root, CheckOptions(ignore=("project/names",))) == []
    policy = (root / "smelt.yml").read_text(encoding="utf-8")
    write_project(
        root, {"smelt.yml": policy.replace("project/names: on", "project/names: off")}
    )
    assert violations(root) == []
