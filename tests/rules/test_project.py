from pathlib import Path

import pytest

from smelt.cli import main
from smelt.config import ConfigError
from smelt.diagnostics.violation import RuleDomain
from smelt.engine.check import CheckOptions
from tests.helpers import check, codes_at, coverage_of, violations, write_project

_POLICY = """
version: 5
project: {root_packages: [app]}
extensions: [.smelt/rules/*.py]
architecture:
  layer_root: app
  layers:
    presentation: [application]
    application: []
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


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        pytest.param(
            """
            import db
            def first():
                db.commit()
            def second():
                import db
                db.commit()
            def other():
                db = client()
                db.commit()
            """,
            [3, 6],
            id="independent-functions",
        ),
        pytest.param(
            """
            async def save():
                from db import commit as persist
                persist()
            def other():
                persist()
            """,
            [3],
            id="local-alias",
        ),
        pytest.param(
            """
            def ambiguous():
                import db
                import db
                db.commit()
            def stable():
                import db
                db.commit()
            """,
            [7],
            id="two-imports-in-one-scope",
        ),
        pytest.param(
            """
            import db
            def ambiguous():
                import db
                db = client()
                db.commit()
            def shadow(db):
                db.commit()
            def relative():
                from . import db
                db.commit()
            db.commit()
            """,
            [11],
            id="hidden-imports",
        ),
        pytest.param(
            """
            def outer():
                import db as store
                def nested():
                    store.commit()
                def shadow(store=store.commit()):
                    store.commit()
            """,
            [4, 5],
            id="closure-and-default",
        ),
        pytest.param(
            """
            import db
            def outer():
                def shadow():
                    import other as db
                    db.commit()
                def sibling():
                    db.commit()
                db.commit()
            db.commit()
            """,
            [7, 8, 9],
            id="inner-import-stays-local",
        ),
        pytest.param(
            """
            import db
            class Service:
                db = client()
                db.commit()
                def save(self):
                    db.commit()
            """,
            [6],
            id="method-skips-class-namespace",
        ),
        pytest.param(
            """
            def save(items):
                import db
                callbacks = [db.commit() for db in items]
                callback = lambda db: db.commit()
                db.commit()
            """,
            [5],
            id="expression-scopes",
        ),
        pytest.param(
            """
            import db
            def replace():
                global db
                db = client()
            db.commit()
            """,
            [],
            id="reassigned-global",
        ),
        pytest.param(
            """
            def outer():
                import db
                def replace():
                    nonlocal db
                    db = client()
                db.commit()
            """,
            [],
            id="reassigned-nonlocal",
        ),
        pytest.param(
            """
            import db
            def replace():
                db.commit = fake
            db.commit()
            """,
            [],
            id="patched-import",
        ),
        pytest.param(
            """
            import db
            def replace(db):
                db.commit = fake
            db.commit()
            """,
            [4],
            id="patched-parameter",
        ),
    ],
)
def test_call_selector_uses_the_import_visible_at_the_call(
    project: Path, source: str, lines: list[int]
) -> None:
    path = "app/application/service.py"
    write_project(project, {path: source})
    found = violations(project, CheckOptions(select=("project/commit",)))
    assert codes_at(found) == [("project/commit", path, line) for line in lines]


def test_call_placement_checks_resolved_calls_across_features(tmp_path: Path) -> None:
    job = "from fastapi_canon import Background as Jobs\nqueue = Jobs()"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/rules.py]
                rules: {project/job-placement: on}
            """,
            ".smelt/rules.py": """
                from smelt.rules import calls, require
                require(
                    "project/job-placement",
                    calls.to("fastapi_canon.Background")
                    .in_package("app.features")
                    .excluding_package("app.features.legacy")
                    .only_in_modules("app.features.*.presentation.jobs.**"),
                    hint="Declare jobs in presentation/jobs.",
                )
            """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            "app/features/alerts/presentation/jobs.py": job,
            "app/features/browser/presentation/jobs/__init__.py": job,
            "app/features/browser/presentation/jobs/replay.py": job,
            "app/features/alerts/infrastructure/runtime.py": job,
            "app/features/alerts/presentation/router.py": """
                import fastapi_canon as canon
                queue: canon.Background = canon.Background()
            """,
            "app/features/alerts/presentation/jobs_extra.py": job,
            "app/features/extra/nested/presentation/jobs.py": job,
            "app/features/legacy/runtime.py": job,
            "app/features/other/types.py": """
                from fastapi_canon import Background
                def register(queue: Background) -> None: pass
            """,
            "app/features/other/local.py": "class Background: pass\nBackground()",
            "app/features/other/service.py": "from other import Background\nBackground()",
            "app/composition.py": job,
        },
    )
    found = violations(root)
    assert sorted((item.path, item.line, item.column) for item in found) == [
        ("app/features/alerts/infrastructure/runtime.py", 2, 9),
        ("app/features/alerts/presentation/jobs_extra.py", 2, 9),
        ("app/features/alerts/presentation/router.py", 2, 27),
        ("app/features/extra/nested/presentation/jobs.py", 2, 9),
    ]
    runtime = next(
        item
        for item in found
        if item.path == "app/features/alerts/infrastructure/runtime.py"
    )
    assert runtime.code == "project/job-placement"
    assert runtime.source_module == "app.features.alerts.infrastructure.runtime"
    assert "app.features.alerts.infrastructure.runtime" in runtime.message
    assert "app.features.*.presentation.jobs.**" in runtime.message
    assert runtime.expected == {
        "call": "fastapi_canon.Background",
        "allowed": ["app.features.*.presentation.jobs.**"],
    }
    assert runtime.hint == "Declare jobs in presentation/jobs."


def test_package_requirement_uses_direct_source_files(project: Path) -> None:
    write_project(project, {"app/presentation/mapper.py": ""})
    options = CheckOptions(select=("project/presentation",))
    assert violations(project, options) == []


_ARCHITECTURE_CODES = {
    "project/commit",
    "project/presentation",
    "project/transport",
}


def test_each_domain_runs_its_own_project_rules(project: Path) -> None:
    write_project(
        project,
        {
            "smelt.yml": _POLICY + "  project/transport: on\n",
            ".smelt/rules/local.py": _DECLARATIONS.replace(
                "forbid, packages", "forbid, imports, packages"
            )
            + 'forbid("project/transport", imports.to_package("db"), hint="Inject it.")\n',
        },
    )
    everything = {item.code for item in violations(project)}
    architecture = violations(project, CheckOptions(domain=RuleDomain.ARCHITECTURE))
    style = violations(project, CheckOptions(domain=RuleDomain.STYLE))
    assert {item.code for item in architecture} == _ARCHITECTURE_CODES
    assert {item.code for item in style} == everything - _ARCHITECTURE_CODES


@pytest.mark.parametrize(
    "selector",
    [
        pytest.param('classes.named("Bad")', id="class"),
        pytest.param('identifiers.containing_words("bad")', id="identifier"),
    ],
)
def test_member_scope_survives_selection_and_guides_planned_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    selector: str,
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
        ".smelt/rules.py": f"""
            from smelt.rules import classes, forbid, identifiers
            forbid("project/member-name",
                   {selector}.in_member("runtimes/agent").in_layer("core"),
                   hint="Use an agent name.")
        """,
    }
    for package in ("agent", "agent_sdk"):
        member = f"runtimes/{package}"
        files[f"{member}/smelt.yml"] = (
            f"architecture:\n  layer_root: {package}\n  layers:\n    core: []\n"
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


_WORDS = """
from smelt.rules import forbid, identifiers, modules, strings

forbid("project/domain-names",
       identifiers.containing_words("portfolio", "held_symbols", "etf", "stock")
       .in_package("app.shared").excluding_package("app.shared.legacy"),
       hint="Move the field to its domain.")
forbid("project/domain-text",
       strings.containing_words("watchlist", "etfs", "held_symbols").in_package("app.shared"),
       hint="Inject the prompt.")
forbid("project/domain-modules",
       modules.containing_words("portfolio", "watchlist", "held_symbols").in_package("app.shared"),
       hint="Move the module.")
"""


@pytest.fixture
def vocabulary(tmp_path: Path) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/words.py]
                rules:
                  project/domain-names: on
                  project/domain-text: on
                  project/domain-modules: on
            """,
            ".smelt/words.py": _WORDS,
            "app/__init__.py": "",
            "app/shared/__init__.py": "",
            "app/shared/legacy/__init__.py": "",
        },
    )


def test_identifier_words_use_python_names_and_whole_tokens(vocabulary: Path) -> None:
    path = "app/shared/model.py"
    write_project(
        vocabulary,
        {
            path: """
                from lib import query as ETFQuery
                class PortfolioSnapshot:
                    held_symbols: list[str]
                    def hasPortfolioAccess(self, heldSymbols):
                        return self.currentStock
                stockholm = held_other_symbols = "stock"
                held, symbols = (1, 2)
                # portfolio
            """,
            "app/shared/legacy/models.py": "class Portfolio: pass",
            "app/shared_api/__init__.py": "class Portfolio: pass",
            "app/shared/legacy_api.py": "STOCK = 1",
        },
    )
    code = "project/domain-names"
    found = violations(vocabulary, CheckOptions(select=(code,)))
    assert sorted((v.path, v.line, v.column) for v in found) == [
        ("app/shared/legacy_api.py", 1, 1),
        (path, 1, 26),
        (path, 2, 7),
        (path, 3, 5),
        (path, 4, 9),
        (path, 4, 34),
        (path, 5, 21),
    ]
    assert all(v.hint == "Move the field to its domain." for v in found)


def test_explain_vocabulary_describes_terms_and_exclusions(
    vocabulary: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(vocabulary)
    assert main(["explain", "project/domain-names"]) == 0
    explanation = capsys.readouterr().out
    assert "identifiers" in explanation
    assert "held_symbols" in explanation
    assert "app.shared.legacy" in explanation
    assert "Move the field to its domain." in explanation


_DOMAIN_RULES = """
from smelt.rules import forbid, identifiers, strings

forbid(
    "project/runtime-domain-names",
    identifiers.containing_words("portfolio", "held_symbols", "etf")
    .in_member("runtimes/agent")
    .excluding_package("agent_runtime.adapters"),
    hint="Move the business model into the owning domain package.",
)

forbid(
    "project/runtime-domain-text",
    strings.containing_words("watchlist", "etfs").in_package("agent_runtime"),
    hint="Inject domain-specific prompts from the domain package.",
)
"""

_DOMAIN_WORKSPACE = {
    "pyproject.toml": '[tool.uv.workspace]\nmembers = ["runtimes/*"]\n',
    "smelt.yml": """
        version: 5
        project: {workspace: uv}
        extensions: [.smelt/rules/domain.py]
        rules:
          project/runtime-domain-names: on
          project/runtime-domain-text: on
    """,
    ".smelt/rules/domain.py": _DOMAIN_RULES,
}


@pytest.mark.parametrize(
    ("package", "adapter", "expected"),
    [
        pytest.param("agent_runtime", "adapters", [], id="no-forbidden-words"),
        pytest.param(
            "agent_runtime",
            "adapters_v2",
            [("meta/unused-project-rule-exclusion", 3)],
            id="renamed-exclusion",
        ),
        pytest.param(
            "agent_runtime_v2",
            "adapters",
            [
                ("meta/unused-project-rule-exclusion", 3),
                ("meta/unknown-project-rule-package", 11),
            ],
            id="renamed-runtime",
        ),
    ],
)
def test_vocabulary_scope_audit_tracks_packages_independently_of_words(
    tmp_path: Path, package: str, adapter: str, *, expected: list[tuple[str, int]]
) -> None:
    directory = f"runtimes/agent/src/{package}"
    root = write_project(
        tmp_path,
        _DOMAIN_WORKSPACE
        | {
            f"{directory}/__init__.py": 'PROMPT = "Review the request"',
            f"{directory}/{adapter}/__init__.py": "class Adapter: pass",
        },
    )
    assert codes_at(violations(root)) == [
        (code, ".smelt/rules/domain.py", line) for code, line in expected
    ]


@pytest.mark.parametrize(
    "adapter",
    [
        pytest.param("", id="only-markers"),
        pytest.param("class Adapter: pass", id="only-excluded-code"),
    ],
)
def test_vocabulary_detects_code_moved_to_another_member(
    tmp_path: Path, adapter: str
) -> None:
    directory = "runtimes/agent/src/agent_runtime"
    root = write_project(
        tmp_path,
        _DOMAIN_WORKSPACE
        | {
            "runtimes/agent/smelt.yml": "architecture: {shared: [agent_runtime]}",
            "runtimes/next/smelt.yml": "architecture: {shared: [next_runtime]}",
            f"{directory}/__init__.py": "",
            f"{directory}/adapters/__init__.py": adapter,
            "runtimes/next/src/next_runtime/__init__.py": "",
            "runtimes/next/src/next_runtime/service.py": 'portfolio = "watchlist"',
        },
    )
    options = CheckOptions(strict_coverage=True)
    [item] = violations(root, options)
    assert (item.code, item.path, item.line) == (
        "meta/empty-project-rule-scope",
        ".smelt/rules/domain.py",
        3,
    )
    assert "runtimes/agent" in item.message
    write_project(root, {f"{directory}/service.py": 'prompt = "Review the request"'})
    assert violations(root, options) == []


def test_string_words_respect_literal_and_interpolation_boundaries(
    vocabulary: Path,
) -> None:
    path = "app/shared/prompts.py"
    write_project(
        vocabulary,
        {
            path: '''
                """watchlist"""
                class Example:
                    "watchlist"
                    def render(self):
                        "watchlist"
                        return f"Review {user} watchlist"
                ROUTE = "/research/etfs/{symbol}"
                PROMPT = """private instructions
                Held Symbols here"""
                OTHER = f"held {name} symbols"
                SPLIT = "held" "symbols"
                BINARY = b"watchlist"
                NAME = f"{watchlist}"
                # watchlist
            ''',
        },
    )
    found = violations(vocabulary)
    assert [(v.line, v.column) for v in found] == [(6, 32), (7, 20), (9, 1)]
    assert all(v.code == "project/domain-text" for v in found)
    assert all(v.hint == "Inject the prompt." for v in found)
    assert "private instructions" not in repr(found)


def test_module_words_match_each_path_segment_independently(vocabulary: Path) -> None:
    write_project(
        vocabulary,
        {
            "app/shared/portfolio_tools.py": "",
            "app/shared/watchlist/__init__.py": "",
            "app/shared/watchlist/view.py": "",
            "app/shared/watchlist/portfolio.py": "",
            "app/shared/held/__init__.py": "",
            "app/shared/held/symbols.py": "",
            "app/shared_api/portfolio.py": "",
        },
    )
    code = "project/domain-modules"
    assert sorted(codes_at(violations(vocabulary))) == [
        (code, "app/shared/portfolio_tools.py", 1),
        (code, "app/shared/watchlist/__init__.py", 1),
        (code, "app/shared/watchlist/portfolio.py", 1),
        (code, "app/shared/watchlist/view.py", 1),
    ]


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
            "from smelt.rules import imports\n"
            "forbid('project/x', imports.to_layer('missing'), hint='Fix.')",
            "unknown architecture layer",
            id="unknown-target-layer",
        ),
        pytest.param(
            "from smelt.rules import imports\n"
            "require('project/x', imports.to_package('app'), hint='Fix.')",
            "through",
            id="missing-entry-point",
        ),
        pytest.param(
            "from smelt.rules import imports\n"
            "require('project/x', imports.to_package('app').through('a..b'), hint='Fix.')",
            "dotted package",
            id="invalid-entry-point",
        ),
        pytest.param(
            "from smelt.rules import imports\n"
            "forbid('project/x', imports.to_package('app').through('.'), hint='Fix.')",
            "invalid or duplicate",
            id="forbid-through",
        ),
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
            "forbid('project/x', classes.named('Bad').in_package('app.core*'), hint='Fix.')",
            "whole segment",
            id="partial-package-wildcard",
        ),
        pytest.param(
            "forbid('project/x', classes.named('Bad').excluding_package('app.**'), hint='Fix.')",
            "whole segment",
            id="recursive-package-wildcard",
        ),
        pytest.param(
            "forbid('project/x', calls.to('db.commit').excluding_package(), hint='Fix.')",
            "excluding_package",
            id="empty-exclusion",
        ),
        pytest.param(
            "require('project/x', calls.to('db.commit'), hint='Fix.')",
            "only_in_modules",
            id="missing-call-placement",
        ),
        pytest.param(
            "require('project/x', calls.to('db.commit').only_in_modules(), hint='Fix.')",
            "only_in_modules",
            id="empty-call-placement",
        ),
        pytest.param(
            "require('project/x', calls.to('db.commit').only_in_modules('app.db', 'app..db'), hint='Fix.')",
            "dotted module pattern",
            id="invalid-call-placement",
        ),
        pytest.param(
            "require('project/x', calls.to('db.commit').only_in_modules('app.db*'), hint='Fix.')",
            "dotted module pattern",
            id="partial-wildcard",
        ),
        pytest.param(
            "forbid('project/x', calls.to('db.commit').only_in_modules('app.db'), hint='Fix.')",
            "only_in_modules",
            id="forbid-call-placement",
        ),
        pytest.param(
            "from smelt.rules import identifiers\n"
            "forbid('project/x', identifiers.containing_words('___'), hint='Fix.')",
            "expected.*word",
            id="no-tokens",
        ),
        pytest.param(
            "from smelt.rules import modules\n"
            "forbid('project/x', modules.containing_words('stock.*'), hint='Fix.')",
            "expected.*word",
            id="no-patterns",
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
                    core: []
                    ui: [core]
                rules: {project/names: on}
            """,
            _SCOPE_RULES: f"""
                from smelt.rules import calls, classes, forbid, packages, require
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
            '.in_package("app.*.storage")',
            "meta/unknown-project-rule-package",
            id="missing-package-pattern",
        ),
        pytest.param(
            '.excluding_package("app.*.storage")',
            "meta/unused-project-rule-exclusion",
            id="missing-exclusion-pattern",
        ),
        pytest.param(
            '.excluding_package("app.core.legacy", "app.*.legacy")',
            "meta/unused-project-rule-exclusion",
            id="exclusion-covered-by-pattern",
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


@pytest.mark.parametrize(
    ("selector", "domain", "other"),
    [
        pytest.param(
            'classes.named("Bad")',
            RuleDomain.STYLE,
            RuleDomain.ARCHITECTURE,
            id="style",
        ),
        pytest.param(
            'calls.to("db.commit")',
            RuleDomain.ARCHITECTURE,
            RuleDomain.STYLE,
            id="architecture",
        ),
    ],
)
def test_scope_diagnostics_run_with_the_domain_of_the_rule(
    tmp_path: Path, selector: str, domain: RuleDomain, other: RuleDomain
) -> None:
    root = _scoped_project(
        tmp_path,
        f'forbid("project/names", {selector}.in_package("app.old"), hint="Move it.")',
    )
    finding = ("meta/unknown-project-rule-package", _SCOPE_RULES, 3)
    assert codes_at(violations(root, CheckOptions(domain=domain))) == [finding]
    assert violations(root, CheckOptions(domain=other)) == []


@pytest.mark.parametrize("domain", [None, *RuleDomain])
def test_an_ignored_scope_finding_counts_as_used_in_every_run(
    tmp_path: Path, domain: RuleDomain | None
) -> None:
    root = _scoped_project(
        tmp_path,
        'forbid("project/names", calls.to("db.commit").in_package("app.old"), hint="Move it.")',
    )
    write_project(
        root,
        {
            "smelt.yml": f"""
                version: 5
                project: {{root_packages: [app]}}
                extensions: [.smelt/rules/*.py]
                rules:
                  project/names: on
                  meta/unused-suppression: on
                ignore:
                  - rule: meta/unknown-project-rule-package
                    paths: [{_SCOPE_RULES}]
                    reason: The package arrives with the next import.
            """
        },
    )
    assert violations(root, CheckOptions(domain=domain)) == []


def test_scope_coverage_counts_eligible_sources_without_violations(
    tmp_path: Path,
) -> None:
    root = _scoped_project(
        tmp_path,
        'forbid("project/names", classes.named("Bad").in_layer("core")'
        '.in_package("app.core").excluding_package("app.core.legacy"), hint="Rename.")',
    )
    assert violations(root) == []


def test_a_package_pattern_covers_one_segment_and_everything_below(
    tmp_path: Path,
) -> None:
    client = "from app.platform import storage"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 6
                project: {root_packages: [app]}
                extensions: [.smelt/architecture.py]
                rules: {project/storage-behind-port: on}
            """,
            ".smelt/architecture.py": """
                from smelt.architecture import forbid, imports
                forbid(
                    "storage-behind-port",
                    imports.from_package("app.features.*.application")
                    .not_from_package("app.features.*.application.legacy")
                    .to_package("app.platform.storage"),
                    hint="Ask for a port.",
                )
            """,
            "app/__init__.py": "",
            "app/platform/__init__.py": "",
            "app/platform/storage.py": "",
            "app/features/billing/application.py": client,
            "app/features/orders/application/send/mail.py": client,
            "app/features/orders/application/legacy/old.py": client,
            "app/features/orders/application_v2.py": client,
            "app/features/orders/infrastructure/db.py": client,
            "app/features/shop/cart/application/add.py": client,
        },
    )
    assert codes_at(violations(root)) == [
        ("project/storage-behind-port", "app/features/billing/application.py", 1),
        (
            "project/storage-behind-port",
            "app/features/orders/application/send/mail.py",
            1,
        ),
    ]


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


def test_call_placement_needs_neither_a_call_nor_a_matching_file(
    tmp_path: Path,
) -> None:
    root = _scoped_project(
        tmp_path,
        'require("project/names", calls.to("db.commit").in_layer("core")'
        '.only_in_modules("app.core.transaction"), hint="Use the transaction.")',
    )
    write_project(root, {"app/ui/__init__.py": "import db\ndb.commit()"})
    assert violations(root) == []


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
    policy = (root / "smelt.yml").read_text(encoding="utf-8")
    write_project(
        root, {"smelt.yml": policy.replace("project/names: on", "project/names: off")}
    )
    assert violations(root) == []


def test_import_selectors_check_direct_targets_and_respect_scope(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            extensions: [.smelt/rules.py]
            architecture:
              features: {root: app.features}
              layers:
                contracts: []
                application: []
              feature_paths:
                contracts: .
                application: application
              import_graph: {type_checking: ignore, transitive: true}
            """,
            ".smelt/rules.py": """
            from smelt.rules import imports, forbid, require
            require("project/entry", imports.from_package("app.features.reminders")
                .to_package("app.features.accounts").through("."), hint="Use the facade.")
            forbid("project/layers", imports.from_layer("application")
                .cross_feature().to_layer("application"), hint="Use contracts.")
            forbid("project/database", imports.to_package("sqlalchemy")
                .in_layer("application").excluding_package("app.features.legacy"),
                hint="Use the repository.")
            """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            "app/features/accounts/__init__.py": "from .application import Recipients",
            "app/features/accounts/application/__init__.py": "class Recipients: ...",
            "app/features/reminders/application/__init__.py": "",
            "app/features/reminders/application/send.py": """
            from app.features.accounts import Recipients as alias
            from ...accounts import application as internal
            import app.features.accounts.application as direct
            from ...accounts.application import Recipients
            from typing import TYPE_CHECKING
            if TYPE_CHECKING:
                from ...accounts import application
            from sqlalchemy import select
            import sqlalchemy_utils
            import app.features.reminders.application
            """,
            "app/features/legacy/application/client.py": """
            from app.features.accounts.application import Recipients
            import sqlalchemy
            """,
        },
    )
    selected = CheckOptions(
        select=("project/entry", "project/layers", "project/database")
    )
    found = violations(root, selected)
    assert sorted(codes_at(found)) == [
        ("project/database", "app/features/reminders/application/send.py", 8),
        ("project/entry", "app/features/reminders/application/send.py", 2),
        ("project/entry", "app/features/reminders/application/send.py", 3),
        ("project/entry", "app/features/reminders/application/send.py", 4),
        ("project/layers", "app/features/legacy/application/client.py", 1),
        ("project/layers", "app/features/reminders/application/send.py", 2),
        ("project/layers", "app/features/reminders/application/send.py", 3),
        ("project/layers", "app/features/reminders/application/send.py", 4),
    ]
    first = next(item for item in found if item.code == "project/entry")
    assert first.target_module == "app.features.accounts.application"
    assert first.hint == "Use the facade."
    assert first.expected
    assert first.expected["allowed"] == ["app.features.accounts"]


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("from app.accounts import User, internal as db", id="mixed"),
        pytest.param(
            "from app.accounts import (\n    User,\n    internal,\n)", id="multiline"
        ),
        pytest.param("import app.accounts, app.accounts.internal", id="dotted"),
        pytest.param("from app.accounts import User, storage", id="module-alias"),
    ],
)
def test_each_boundary_reports_a_submodule_once(tmp_path: Path, statement: str) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/rules.py]
                rules: {project/entry: on}
                architecture:
                  packages:
                    accounts:
                      match: app.accounts
                      public: [".", internal]
                      public_by_consumer: {app.main: ["."]}
            """,
            ".smelt/rules.py": """
                from smelt.rules import imports, require
                require("project/entry", imports.from_package("app.main")
                    .to_package("app.accounts").through("."), hint="Use the facade.")
            """,
            "app/__init__.py": "",
            "app/accounts/__init__.py": """
                from .internal import User
                from . import internal as storage
            """,
            "app/accounts/internal.py": "class User: pass",
            "app/main.py": f"from app.accounts import User\n{statement}",
        },
    )
    assert [
        (item.code, item.line, item.target_module) for item in violations(root)
    ] == [
        ("api/forbidden-module-import", 2, "app.accounts.internal"),
        ("project/entry", 2, "app.accounts.internal"),
    ]


def test_instance_rule_matches_imports_in_scope_with_one_free_name(
    tmp_path: Path,
) -> None:
    config = """version: 5
project: {root_packages: [app]}
extensions: [.smelt/rules/jobs.py]
rules: {project/jobs-name: on}
"""
    declaration = """from smelt.rules import instances, require
require("project/jobs-name", instances.of("jobs.Group").in_package("app.tasks").when_unique().named("jobs"),hint="Use jobs here.")
"""
    header = "from jobs import Group as G\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            ".smelt/rules/jobs.py": declaration,
            "app/__init__.py": header + "other = G()",
            "app/tasks/__init__.py": header + "jobs = G()",
            "app/tasks/one.py": header + "_my_jobs: G = G()",
            "app/tasks/many.py": header + "one = G()\ntwo = G()",
            "app/tasks/conflict.py": header + "jobs = 1\nextra = G()",
            "app/tasks/local.py": header + "def run():\n    other = G()",
            "app/tasks/shadow.py": header + "G = other\nother = G()",
        },
    )
    [finding] = violations(root)
    assert (finding.path, finding.hint) == ("app/tasks/one.py", "Use jobs here.")
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_jobs"
