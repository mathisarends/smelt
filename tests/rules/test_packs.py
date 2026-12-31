from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import (
    add_sample_pack,
    codes_at,
    pack_project,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_pack_selectors_use_the_declared_types_and_keywords(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/routes.py": """
                from sample import Router as Api, Record, Fault
                api = Api()
                class Job(Record): ...
                missing = Fault()
                @api.get()
                def start(): ...
                @api.get(label="stop")
                def stop(): ...
                @api.get(public=False)
                def internal(): ...
                @other.get()
                def unrelated(): ...
            """,
            "app/records.py": "from sample import Record\nclass Order(Record): ...\n",
        },
    )
    add_sample_pack(root)
    assert violations(root) == []
    found = violations(root, CheckOptions(select=("sample",)))
    assert codes_at(found) == [
        ("sample/local-declaration", "app/routes.py", 3),
        ("sample/local-declaration", "app/routes.py", 4),
        ("sample/missing-label", "app/routes.py", 5),
    ]


FACTORY_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
FACTORY_OPTIONS = CheckOptions(select=("dishka/redundant-provider",))
FORWARD = "from dishka import Provider, Scope, provide\nclass AdminProvider(Provider):\n    scope = Scope.REQUEST\n    @provide\n    def query(self, session: AsyncSession) -> AdminUserQuery:\n        return SqlAdminUserQuery(session)\n"
FACTORY_SOURCE = FORWARD + (
    "\nclass SqlAdminUserQuery:\n    def __init__(self, session: AsyncSession): ...\n"
)


def _factory_project(
    tmp_path: Path, source: str = FACTORY_SOURCE, config: str = FACTORY_CONFIG
) -> Path:
    return pack_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/providers.py": source},
        packs=("dishka",),
    )


@pytest.mark.parametrize(
    "constructor",
    [
        "def __init__(self, session: list[Session], retries: int = 0): ...",
        "def __init__(self, session: Iterable[Session]): ...",
        "def __init__(self, session: list[Other]): ...",
        "def __init__(self, session: Annotated[list[Session], marker]): ...",
        "def __init__(self, session): ...",
        "def __init__(self, *sessions: Session): ...",
    ],
)
def test_factory_that_changes_constructor_dependencies_stays(
    tmp_path: Path, constructor: str
) -> None:
    source = FORWARD.replace("AsyncSession", "list[Session]")
    source += f"class SqlAdminUserQuery:\n    {constructor}\n"
    assert violations(_factory_project(tmp_path, source), FACTORY_OPTIONS) == []


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [
        ("from app.db import Session as Db", 1),
        ("from app.other import Session as Db", 0),
    ],
)
def test_constructor_resolves_dependencies_through_imports(
    tmp_path: Path, dependency: str, expected: int
) -> None:
    root = pack_project(
        tmp_path,
        {
            "smelt.yml": FACTORY_CONFIG,
            "app/__init__.py": "from .queries import SqlAdminUserQuery\n",
            "app/queries.py": (
                "from app.db import Session\n"
                "class SqlAdminUserQuery:\n"
                "    def __init__(self, db: list[Session]): ...\n"
            ),
            "app/providers.py": (
                "from app import SqlAdminUserQuery\n"
                f"{dependency}\n" + FORWARD.replace("AsyncSession", "list[Db]")
            ),
        },
        packs=("dishka",),
    )
    assert len(violations(root, FACTORY_OPTIONS)) == expected


def test_reports_constructor_forwarding_from_issue_64(tmp_path: Path) -> None:
    root = _factory_project(tmp_path)
    [finding] = violations(root, FACTORY_OPTIONS)
    assert (finding.code, finding.line) == ("dishka/redundant-provider", 5)
    assert finding.expected is not None
    assert (
        finding.expected["suggested_registration"]
        == "provide(SqlAdminUserQuery, provides=AdminUserQuery)"
    )
    assert (root / "app/providers.py").read_text() == FACTORY_SOURCE


def test_keyword_dependencies_and_decorator_options_are_preserved(
    tmp_path: Path,
) -> None:
    source = (
        FACTORY_SOURCE.replace("@provide", "@provide(scope=Scope.REQUEST, cache=False)")
        .replace("session: AsyncSession", "session: AsyncSession, user: User")
        .replace(
            "SqlAdminUserQuery(session)",
            "SqlAdminUserQuery(user=user, session=session)",
        )
    )
    root = _factory_project(tmp_path, source)
    [finding] = violations(root, FACTORY_OPTIONS)
    assert finding.expected is not None
    assert (
        finding.expected["suggested_registration"]
        == "provide(SqlAdminUserQuery, scope=Scope.REQUEST, cache=False, provides=AdminUserQuery)"
    )


@pytest.mark.parametrize(
    "source",
    [
        FORWARD,
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)",
            "return SqlAdminUserQuery(transform(session))",
        ),
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)", "yield SqlAdminUserQuery(session)"
        ),
        FACTORY_SOURCE.replace("def query", "async def query"),
        FACTORY_SOURCE.replace(
            "session: AsyncSession", "session: AsyncSession = default_session"
        ),
        FACTORY_SOURCE.replace("@provide", "@other\n    @provide"),
        FACTORY_SOURCE.replace("Provider):", "Provider, Mixin):"),
        FACTORY_SOURCE.replace("@provide", "@provide(when=condition)"),
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)", "return self.build(session)"
        ),
        FACTORY_SOURCE.replace(
            "return SqlAdminUserQuery(session)", "return SqlAdminUserQuery()"
        ),
        FACTORY_SOURCE.replace(
            "class AdminProvider", "provide = custom\nclass AdminProvider"
        ),
    ],
)
def test_nontrivial_or_uncertain_factories_are_preserved(
    tmp_path: Path, source: str
) -> None:
    assert violations(_factory_project(tmp_path, source), FACTORY_OPTIONS) == []


@pytest.mark.parametrize("decorator", ["@provide", "@provide(scope=Scope.APP)"])
def test_factory_without_dependencies_forwards_nothing(
    tmp_path: Path, decorator: str
) -> None:
    source = (
        "from dishka import Provider, Scope, provide\n"
        "class RedisProvider(Provider):\n"
        "    scope = Scope.APP\n"
        f"    {decorator}\n"
        "    def settings(self) -> RedisSettings:\n"
        "        return RedisSettings()\n"
    )
    assert violations(_factory_project(tmp_path, source), FACTORY_OPTIONS) == []


def test_aliases_and_opt_in_off_and_suppressions(tmp_path: Path) -> None:
    source = (
        FACTORY_SOURCE.replace(
            "from dishka import Provider, Scope, provide", "import dishka as di"
        )
        .replace("(Provider)", "(di.Provider)")
        .replace("Scope.REQUEST", "di.Scope.REQUEST")
        .replace("@provide", "@di.provide")
    )
    root = _factory_project(tmp_path, source)
    assert violations(root) == []
    (finding,) = violations(root, FACTORY_OPTIONS)
    assert finding.code == "dishka/redundant-provider"
    assert finding.expected is not None
    assert finding.expected["suggested_registration"] == (
        "di.provide(SqlAdminUserQuery, provides=AdminUserQuery)"
    )
    _factory_project(
        tmp_path,
        source,
        FACTORY_CONFIG
        + "overrides:\n  legacy: {match: app, rules: {dishka/redundant-provider: off}}\n",
    )
    assert violations(root, FACTORY_OPTIONS) == []
    _factory_project(
        tmp_path,
        source.replace(
            "def query(self, session: AsyncSession) -> AdminUserQuery:",
            "def query(self, session: AsyncSession) -> AdminUserQuery:  # smelt: ignore[dishka/redundant-provider] -- Retains a framework factory contract.",
        ),
    )
    assert violations(root, FACTORY_OPTIONS) == []
