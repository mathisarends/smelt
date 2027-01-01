from __future__ import annotations

import ast
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from smelt.analysis.native import request
from smelt.config import ConfigError
from smelt.diagnostics.violation import RuleDomain
from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

if TYPE_CHECKING:
    from collections.abc import Iterable

ROOT = Path(__file__).parents[1]
_ARCHITECTURE = ".smelt/architecture.py"
_STYLE = ".smelt/style.py"
_POLICY = """
version: 6
project: {root_packages: [app]}
extensions: [.smelt/architecture.py, .smelt/style.py]
architecture:
  layer_root: app
  layers:
    core: []
    web: [core]
rules:
  project/job-placement: on
  project/settings-facade: on
  project/stdlib-core: on
  project/business-names: on
  project/business-text: on
  project/comment-language: on
  project/handler: on
  project/console: on
"""
_ARCHITECTURE_RULES = """
from smelt.architecture import calls, forbid, identifiers, imports, require, strings

BUSINESS_WORDS = ("portfolio", "held_symbols")

require("job-placement", calls.to("sample.Job").only_in_modules("app.web.jobs"), hint="Move the job.")
forbid("settings-facade", imports.to_package("app.web.settings").not_from_package("app.web"), hint="Use the facade.")
forbid("stdlib-core", imports.from_layer("core").to_package("pydantic"), hint="Use a dataclass.")
forbid("business-names", identifiers.containing_words(*BUSINESS_WORDS).in_layer("core"), hint="Move it.")
forbid("business-text", strings.containing_words("etf", *BUSINESS_WORDS).in_package("app.core"), hint="Inject it.")
"""
_STYLE_RULES = """
from smelt.style import calls, classes, comments, forbid, require

forbid("comment-language", comments.containing_words("simply"), hint="Explain why.")
require("handler", classes.name_ends_with("Handler").method("handle").is_async(), hint="Define async def handle.")
forbid("console", calls.to("rich.print").not_in_package("app.web"), hint="Use the logger.")
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": _POLICY,
            _ARCHITECTURE: _ARCHITECTURE_RULES,
            _STYLE: _STYLE_RULES,
            "app/__init__.py": "",
            "app/core/__init__.py": "",
            "app/core/model.py": """
                from pydantic import BaseModel
                from rich import print
                from sample import Job
                import app.web.settings
                # Simply run it.
                class RunHandler: pass
                portfolio = Job()
                print("etf and held symbols")
            """,
            "app/web/__init__.py": "",
            "app/web/jobs.py": """
                from rich import print
                from sample import Job
                from app.web.settings import LIMIT
                portfolio = Job()
                print("portfolio")
            """,
            "app/web/settings.py": "LIMIT = 1\n",
        },
    )


def test_the_imported_module_decides_the_domain(project: Path) -> None:
    path = "app/core/model.py"
    architecture = [
        ("architecture/forbidden-layer-dependency", path, 4),
        ("project/business-names", path, 7),
        ("project/business-text", path, 8),
        ("project/job-placement", path, 7),
        ("project/settings-facade", path, 4),
        ("project/stdlib-core", path, 1),
    ]
    style = [
        ("project/comment-language", path, 5),
        ("project/console", path, 8),
        ("project/handler", path, 6),
    ]
    found = violations(project, CheckOptions(domain=RuleDomain.ARCHITECTURE))
    assert sorted(codes_at(found)) == architecture
    found = violations(project, CheckOptions(domain=RuleDomain.STYLE))
    assert sorted(codes_at(found)) == style
    assert sorted(codes_at(violations(project))) == sorted([*architecture, *style])


def test_old_declarations_keep_their_findings(project: Path) -> None:
    before = codes_at(violations(project))
    old = (
        _ARCHITECTURE_RULES.replace("not_from_package", "excluding_package")
        .replace("smelt.architecture", "smelt.rules")
        .replace('forbid("', 'forbid("project/')
        .replace('require("', 'require("project/')
    )
    write_project(project, {_ARCHITECTURE: old})
    assert codes_at(violations(project)) == before


@pytest.mark.parametrize(
    ("declaration", "message"),
    [
        pytest.param(
            "from smelt.style import imports",
            "part of smelt.architecture",
            id="imports",
        ),
        pytest.param(
            "from smelt.architecture import comments",
            "part of smelt.style",
            id="comments",
        ),
        pytest.param(
            "from smelt.architecture import packages",
            "architecture.packages in smelt.yml",
            id="packages",
        ),
        pytest.param(
            "from smelt.architecture import RulePack",
            "is for rule packs",
            id="pack-in-a-rule-file",
        ),
        pytest.param(
            "from smelt.style import classes as types", "without an alias", id="alias"
        ),
        pytest.param(
            "from .style import classes",
            "smelt.style or smelt.architecture",
            id="other",
        ),
        pytest.param(
            "from smelt.style import classes\nfrom smelt.architecture import calls",
            "a file of their own",
            id="two-domains",
        ),
        pytest.param(
            'from smelt.style import classes, forbid\nforbid("project/x", classes.named("Bad"), hint="Fix.")',
            "without a prefix",
            id="prefix",
        ),
        pytest.param(
            'from smelt.style import classes, forbid\nforbid("BadName", classes.named("Bad"), hint="Fix.")',
            "project/forbidden-name",
            id="spelling",
        ),
        pytest.param(
            'from smelt.style import calls, require\nrequire("x", calls.to("a.b").only_in_modules("a"), hint="Fix.")',
            "declare it with smelt.architecture",
            id="placement-in-style",
        ),
        pytest.param(
            'from smelt.style import classes, forbid\nforbid("x", classes.named("Bad").excluding_package("app"), hint="Fix.")',
            "not_in_package",
            id="old-exclusion",
        ),
        pytest.param(
            'from smelt.architecture import forbid, imports\nforbid("x", imports.to_package("a").excluding_package("app"), hint="Fix.")',
            "not_from_package",
            id="old-caller-exclusion",
        ),
        pytest.param(
            'from smelt.architecture import forbid, imports\nforbid("x", imports.in_package("app").to_package("a"), hint="Fix.")',
            "from_package",
            id="caller-synonym",
        ),
        pytest.param(
            'from smelt.style import classes, forbid\nforbid("x", classes.named("Bad").in_member("libs/a"), hint="Fix.")',
            "the member's smelt.yml",
            id="member",
        ),
        pytest.param(
            'from smelt.architecture import forbid, imports\nforbid("x", imports.from_package("a").from_package("b").to_package("c"), hint="Fix.")',
            "duplicate from_package",
            id="two-callers",
        ),
    ],
)
def test_domain_modules_explain_what_they_reject(
    project: Path, declaration: str, message: str
) -> None:
    write_project(project, {_STYLE: declaration})
    with pytest.raises(ConfigError, match=message):
        violations(project)


@pytest.mark.parametrize(
    ("constant", "argument", "message"),
    [
        pytest.param("WORDS = ()", "*WORDS", "at least one string", id="empty"),
        pytest.param("WORDS = ('a', 1)", "*WORDS", "string literal", id="number"),
        pytest.param("WORDS = ['a']", "*WORDS", "such as WORDS", id="list"),
        pytest.param("WORDS = tuple('a')", "*WORDS", "such as WORDS", id="call"),
        pytest.param("A = WORDS = ('a',)", "*WORDS", "such as WORDS", id="two-names"),
        pytest.param(
            "WORDS = ('a',)\nWORDS = ('b',)", "*WORDS", "already defined", id="again"
        ),
        pytest.param("forbid = ('a',)", "'a'", "already defined", id="imported-name"),
        pytest.param("WORDS = ('a',)", "*OTHER", "defined above", id="unknown"),
        pytest.param("WORDS = ('a',)", "*('a',)", "defined above", id="inline"),
        pytest.param("WORDS = ('a',)", "WORDS", "string literal", id="not-unpacked"),
    ],
)
def test_constants_hold_only_fixed_strings(
    project: Path, constant: str, argument: str, message: str
) -> None:
    source = f"from smelt.style import comments, forbid\n{constant}\nforbid('x', comments.containing_words({argument}), hint='Fix.')"
    write_project(project, {_STYLE: source})
    with pytest.raises(ConfigError, match=message):
        violations(project)


@pytest.mark.parametrize("module", ["architecture", "style"])
def test_editor_declarations_match_the_checker(module: str) -> None:
    stub = ast.parse((ROOT / f"smelt/{module}.pyi").read_text(encoding="utf-8"))
    names = set(_public_names(stub.body))
    probe = '"probe", calls.to("a.b"), hint="Fix."'
    pack_source = f'from smelt.{module} import {", ".join(sorted(names - {"forbid", "require"}))}\npack = RulePack("sample")\npack.forbid({probe})\n'
    built: dict[str, Any] = request(
        "--internal-project-rules", {"path": "pack.py", "source": pack_source}
    )
    assert built["manifest"]["domain"] == module
    subjects = {name for name in _subjects(stub.body) if not name.startswith("_")}
    rule_source = f"from smelt.{module} import {', '.join(sorted(subjects | {'forbid', 'require'}))}\nforbid({probe})\n"
    compiled: dict[str, Any] = request(
        "--internal-project-rules",
        {"files": [("rules.py", rule_source)], "layers": [], "members": []},
    )
    assert [(rule["code"], rule["domain"]) for rule in compiled["rules"]] == [
        ("project/probe", module)
    ]


def _subjects(body: Iterable[ast.stmt]) -> Iterable[str]:
    for node in body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node.target.id


def _public_names(body: list[ast.stmt]) -> Iterable[str]:
    yield from _subjects(body)
    for node in body:
        if isinstance(node, ast.ClassDef | ast.FunctionDef):
            if not node.name.startswith("_"):
                yield node.name
        elif isinstance(node, ast.ImportFrom):
            yield from (alias.asname for alias in node.names if alias.asname)
