from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions
from smelt.engine.targets import resolve_target
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation

CONFIG = "version: 5\nproject:\n  root_packages:\n  - app\noverrides:\n  helpers:\n    match: app\n    rules:\n      visibility/prefer-private-symbol: on\n      layout/misplaced-static-helper: on\n"
UNUSED_CONFIG = CONFIG + "      complexity/unused-definition: on\n"


def _project(tmp_path: Path, source: str, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/browser.py": source},
    )


def test_exported_class_keeps_public_api_but_still_reviews_private_static_helpers(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    @staticmethod\n    def normalize(value): return value.strip()\n    @staticmethod\n    def _prepare(value): return value.strip()\n    def run(self, value): return self._prepare(value)\n",
    )
    (root / "app/__init__.py").write_text(
        "from .browser import Browser\n", encoding="utf-8"
    )

    [finding] = violations(root)
    assert finding.code == "layout/misplaced-static-helper"
    assert finding.expected is not None
    assert finding.expected["method"] == "_prepare"


def test_composition_root_preserves_runtime_entry_points(tmp_path: Path) -> None:
    config = (
        "version: 5\nproject: {workspace: uv}\n"
        "rules: {visibility/prefer-private-symbol: on}\n"
    )
    member = "services/api/smelt.yml"
    entry = "services/api/src/api/main.py"
    helper = "services/api/src/api/impl.py"
    source = "ENTRY_SETTINGS = 1\ndef create_app(): return ENTRY_SETTINGS\n"
    root = write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
            "smelt.yml": config,
            member: "architecture: {composition_root: [api.main]}\n",
            "services/api/src/api/__init__.py": "",
            entry: source,
            helper: source,
        },
    )

    found = violations(root)
    assert {(v.path, v.code) for v in found} == {
        (helper, "visibility/prefer-private-symbol"),
        (helper, "visibility/prefer-private-symbol"),
    }

    write_project(root, {member: "architecture: {wiring: [api.main]}\n"})
    assert {(v.path, v.code) for v in violations(root)} == {
        (helper, "visibility/prefer-private-symbol"),
        (helper, "visibility/prefer-private-symbol"),
        (entry, "visibility/prefer-private-symbol"),
        (entry, "visibility/prefer-private-symbol"),
    }


def test_internal_async_public_method_including_callback_reference(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """
        class Browser:
            async def emit(self, event):
                await send(event)
            async def run(self):
                await self.emit('ready')
                install(emit=self.emit)
        Browser().run()
        """,
    )
    [finding] = violations(root)
    assert (finding.code, finding.path, finding.line) == (
        "visibility/prefer-private-symbol",
        "app/browser.py",
        2,
    )
    assert finding.expected is not None
    assert finding.expected["class"] == "Browser"
    assert finding.expected["suggested_name"] == "_emit"
    assert finding.expected["observed_usage"] == "internal-only"
    assert finding.expected["internal_references"] == [5, 6]
    assert finding.expected["automatic_rename"] is False


@pytest.mark.parametrize("signature", ["def emit(self)", "async def emit(this, /)"])
def test_unused_public_instance_methods_are_left_to_unused_definition(
    tmp_path: Path, signature: str
) -> None:
    root = _project(
        tmp_path, f"class Browser:\n    {signature}: pass\nBrowser()", UNUSED_CONFIG
    )
    [finding] = violations(root)
    assert finding.code == "complexity/unused-definition"
    assert finding.expected is not None
    assert finding.expected["kind"] == "method"
    assert finding.expected["definition"] == "Browser.emit"


@pytest.mark.parametrize(
    "consumer",
    [
        "Browser().emit()",
        "browser = Browser()\nbrowser.emit()",
        "callback = Browser.emit",
        "def consume(browser): browser.emit()",
        "def consume(browser): return browser.emit",
        "def consume(browser): return getattr(browser, 'emit')",
        "class Other:\n    def run(self, browser): browser.emit()\nOther().run(None)",
    ],
)
def test_external_calls_callbacks_and_unknown_same_named_receivers_preserve_methods(
    tmp_path: Path, consumer: str
) -> None:
    root = _project(tmp_path, "class Browser:\n    def emit(self): pass\n" + consumer)
    assert not any(
        finding.expected and finding.expected.get("member") == "emit"
        for finding in violations(root)
    )


def test_method_accesses_from_tests_count_as_external_uses(tmp_path: Path) -> None:
    root = _project(tmp_path, "class Browser:\n    def emit(self): pass")
    write_project(
        root,
        {
            "tests/test_browser.py": "from app.browser import Browser\ndef test_emit(): Browser().emit()"
        },
    )
    assert violations(root) == []


@pytest.mark.parametrize(
    "body",
    [
        "def callback(other): return other.emit\n        return callback",
        "return lambda self: self.emit",
        "return [self.emit for self in objects]",
        "self = external\n        return self.emit",
        "Browser = external\n        return Browser.emit",
    ],
)
def test_shadowed_and_unresolved_receivers_inside_class_helpers_preserve_visibility(
    tmp_path: Path, body: str
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    def emit(self): pass\n    def run(self):\n        "
        + body
        + "\nBrowser().run()",
    )
    assert violations(root) == []


def test_nested_closure_keeps_the_owning_instance_reference_internal(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    def emit(self): pass\n    def run(self):\n        def callback(): return self.emit\n        return callback\nBrowser().run()",
    )
    [finding] = violations(root)
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_emit"
    assert finding.expected["observed_usage"] == "internal-only"


def test_existing_private_instance_attributes_are_not_suggested_as_rename_targets(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    def __init__(self, callback): self._emit = callback\n    def emit(self, event): return self._emit(event)\n    def run(self): return self.emit('ready')\nBrowser(None).run()",
    )
    [finding] = violations(root)
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_emit_internal"


@pytest.mark.parametrize(
    "source",
    [
        "class Browser:\n    def _emit(self): pass\n    def __str__(self): return 'browser'",
        "class Browser:\n    @property\n    def status(self): return 'ready'",
        "class Browser:\n    @classmethod\n    def open(cls): return cls()",
        "@framework\nclass Browser:\n    def emit(self): pass",
        "class Browser(Protocol):\n    def emit(self): pass",
        "class Browser(metaclass=Meta):\n    def emit(self): pass",
        "class Browser:\n    def emit(self): pass\nclass Child(Browser): pass",
        "class Browser:\n    def emit(self): pass\n    emit = callback",
        "class Browser:\n    def emit(self): pass\n    if condition:\n        def emit(self): pass",
        "def outer():\n    class Browser:\n        def emit(self): pass",
    ],
)
def test_private_special_decorated_inherited_and_uncertain_methods_are_preserved(
    tmp_path: Path, source: str
) -> None:
    root = _project(tmp_path, source)
    found = violations(root, CheckOptions(select=("visibility/prefer-private-symbol",)))
    assert not any(
        finding.expected and finding.expected.get("kind") == "method"
        for finding in found
    )


def test_inheritance_through_facades_and_aliases_preserves_base_methods(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, "class Browser:\n    def emit(self): pass")
    write_project(
        root,
        {
            "app/__init__.py": "from .browser import Browser as PublicBrowser",
            "app/child.py": "from app import PublicBrowser as Base\nclass Child(Base): pass",
        },
    )
    assert violations(root) == []


def test_generic_subclasses_preserve_base_method_visibility(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "class Browser[T]:\n    def emit(self): pass\nclass Child(Browser[int]): pass",
    )
    assert violations(root) == []


def test_local_public_module_helpers_are_reviewed_and_unused_ones_left_to_removal(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "__all__ = ['run']\ndef normalize(value): return value.strip()\ndef unused(): pass\ndef run(value): return normalize(value)",
        UNUSED_CONFIG,
    )
    found = violations(root)
    assert [(finding.code, finding.line) for finding in found] == [
        ("visibility/prefer-private-symbol", 2),
        ("complexity/unused-definition", 3),
    ]
    assert found[0].expected is not None
    assert found[0].expected["suggested_name"] == "_normalize"


@pytest.mark.parametrize(
    "consumer",
    [
        "from app.browser import normalize",
        "from .browser import normalize as clean",
        "import app.browser as browser\nvalue = browser.normalize('a')",
        "from app import browser\nvalue = browser.normalize('a')",
        "from app.browser import *",
        "import app.browser as browser\nconsume(browser)",
    ],
)
def test_module_function_consumers_preserve_visibility(
    tmp_path: Path, consumer: str
) -> None:
    root = _project(tmp_path, "def normalize(value): return value.strip()")
    write_project(root, {"app/consumer.py": consumer})
    assert violations(root) == []


@pytest.mark.parametrize(
    "source",
    [
        "__all__ = ['normalize']\ndef normalize(value): return value.strip()",
        "__all__ = exports()\ndef normalize(value): return value.strip()",
        "@register\ndef normalize(value): return value.strip()",
        "def _normalize(value): return value.strip()",
        "def normalize(value): return value.strip()\nnormalize = replacement",
    ],
)
def test_module_exports_and_decorated_private_or_rebound_functions_are_preserved(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source)) == []


def test_test_only_module_function_stays_with_vis009_without_duplicate_findings(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "def normalize(value): return value.strip()",
        CONFIG + "rules:\n  visibility/prefer-private-symbol: on\n",
    )
    write_project(root, {"tests/test_browser.py": "from app.browser import normalize"})
    [finding] = violations(root)
    assert finding.code == "visibility/prefer-private-symbol"


@pytest.mark.parametrize(
    ("decorator", "imports"),
    [
        ("staticmethod", ""),
        ("builtins.staticmethod", "import builtins\n"),
        ("static", "from builtins import staticmethod as static\n"),
    ],
)
@pytest.mark.parametrize("keyword", ["def", "async def"])
def test_internal_static_helpers_prefer_private_module_functions(
    tmp_path: Path, decorator: str, imports: str, keyword: str
) -> None:
    root = _project(
        tmp_path,
        imports
        + f"class Browser:\n    @{decorator}\n    {keyword} normalize(value):\n        return value.strip()\n    def run(self, value):\n        return self.normalize(value)\nBrowser().run('a')",
    )
    [finding] = violations(root)
    assert finding.code == "layout/misplaced-static-helper"
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_normalize"
    assert finding.expected["destination"] == "app.browser"
    assert finding.expected["automatic_extraction"] is False


def test_private_static_helper_can_be_unused_or_called_by_class_name(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    @staticmethod\n    def _normalize(value): return value.strip()\n    def run(self): return Browser._normalize('a')\nBrowser().run()",
    )
    [finding] = violations(root)
    assert finding.code == "layout/misplaced-static-helper"
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_normalize"
    assert finding.expected["internal_references"] == [4]


@pytest.mark.parametrize("base", ["", "(Repository)"])
def test_issue_69_query_helpers_follow_the_existing_static_helper_contract(
    tmp_path: Path, base: str
) -> None:
    source = f"""from typing import Any
from sqlalchemy import Text, cast, literal, or_

class Query{base}:
    @staticmethod
    def _build_match_clause(column: Any, q: str):
        column_as_text = cast(column, Text)
        query_as_text = cast(literal(q), Text)
        return or_(column.ilike(f"%{{q}}%"), column_as_text.op("%")(query_as_text))

    @staticmethod
    def _created_at_sort(column: Any, sort: SortDirection):
        if sort == SortDirection.ASC:
            return column.asc()
        return column.desc()

    def search(self, column: Any, q: str, sort: SortDirection):
        return self._build_match_clause(column, q), self._created_at_sort(column, sort)
"""
    root = _project(tmp_path, source, "version: 5\nproject: {root_packages: [app]}\n")

    found = violations(root, CheckOptions(select=("layout/misplaced-static-helper",)))

    methods = [] if base else ["_build_match_clause", "_created_at_sort"]
    assert [finding.code for finding in found] == [
        "layout/misplaced-static-helper"
    ] * len(methods)
    assert [(finding.expected or {}).get("method") for finding in found] == methods
    assert [
        (finding.expected or {}).get("automatic_extraction") for finding in found
    ] == [False] * len(methods)
    assert (root / "app/browser.py").read_text() == source


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "class Browser:\n    @staticmethod\n    def normalize(value): return value.strip()\nBrowser.normalize('a')",
            id="public-call",
        ),
        pytest.param(
            "class Browser:\n    @staticmethod\n    def normalize(value): return value.strip()\ncallback = Browser.normalize",
            id="callback",
        ),
        pytest.param(
            "class Browser:\n    @staticmethod\n    @register\n    def normalize(value): return value.strip()",
            id="additional-decorator",
        ),
        pytest.param(
            "class Browser:\n    @staticmethod\n    def normalize(value): return __class__.prefix + value",
            id="class-cell",
        ),
        pytest.param(
            "class Browser:\n    @staticmethod\n    def normalize(value): return super().normalize(value)",
            id="super-call",
        ),
        pytest.param(
            "class Browser:\n    prefix = 'x'\n    @staticmethod\n    def normalize(value=prefix): return value",
            id="class-default",
        ),
        pytest.param(
            "class Browser:\n    prefix = 'x'\n    @staticmethod\n    def normalize(value): return Browser.prefix + value",
            id="class-reference",
        ),
        pytest.param(
            "class Browser(Base):\n    @staticmethod\n    def normalize(value): return value.strip()",
            id="inherited-class",
        ),
        pytest.param(
            "class Browser:\n    @staticmethod\n    def normalize(value): return value.strip()\nclass Child(Browser): pass",
            id="subclass",
        ),
        pytest.param(
            "staticmethod = custom\nclass Browser:\n    @staticmethod\n    def normalize(value): return value.strip()",
            id="module-shadowing",
        ),
        pytest.param(
            "class Browser:\n    staticmethod = custom\n    @staticmethod\n    def normalize(value): return value.strip()",
            id="class-shadowing",
        ),
        pytest.param(
            "class Browser[T]:\n    @staticmethod\n    def normalize(value: T): return value",
            id="type-parameter",
        ),
        pytest.param(
            "class Browser:\n    class Options: pass\n    @staticmethod\n    def normalize(value: Options): return value",
            id="nested-annotation",
        ),
    ],
)
def test_static_apis_decorators_class_dependencies_and_shadowed_decorators_are_preserved(
    tmp_path: Path, source: str
) -> None:
    assert (
        violations(
            _project(tmp_path, source),
            CheckOptions(select=("layout/misplaced-static-helper",)),
        )
        == []
    )


def test_static_extraction_suggests_a_name_free_in_the_module_namespace(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "def _normalize(value): return value\nclass Browser:\n    @staticmethod\n    def _normalize(value): return value.strip()\n    def run(self): return self._normalize('a')\nBrowser().run()",
    )
    [finding] = violations(root)
    assert finding.code == "layout/misplaced-static-helper"
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_normalize_internal"


@pytest.mark.parametrize(
    "code", ["visibility/prefer-private-symbol", "layout/misplaced-static-helper"]
)
@pytest.mark.parametrize(
    ("config", "options"),
    [
        ("version: 5\nproject: {root_packages: [app]}", CheckOptions()),
        (
            CONFIG.replace(": on", ": off"),
            CheckOptions(
                select=(
                    "visibility/prefer-private-symbol",
                    "layout/misplaced-static-helper",
                )
            ),
        ),
    ],
)
def test_member_rules_are_opt_in_and_package_off_overrides_selection(
    tmp_path: Path, code: str, config: str, options: CheckOptions
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    def emit(self): pass\n    @staticmethod\n    def normalize(value): return value.strip()",
        config,
    )
    assert not any(finding.code == code for finding in violations(root, options))


def test_closest_allow_overrides_apply_to_both_member_policies(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "",
        CONFIG
        + "  compat:\n    match: app.compat\n    rules:\n      visibility/prefer-private-symbol: 'off'\n      layout/misplaced-static-helper: 'off'\n",
    )
    write_project(
        root,
        {
            "app/compat/__init__.py": "",
            "app/compat/browser.py": "class Browser:\n    def emit(self): pass\n    @staticmethod\n    def normalize(value): return value.strip()",
        },
    )
    assert violations(root) == []


@pytest.mark.parametrize(
    ("code", "source"),
    [
        (
            "visibility/prefer-private-symbol",
            "class Browser:\n    def emit(self): pass  # smelt: ignore[visibility/prefer-private-symbol] -- third-party callback contract\n    def run(self): self.emit()\nBrowser().run()",
        ),
        (
            "layout/misplaced-static-helper",
            "class Browser:\n    @staticmethod\n    def normalize(value): return value.strip()  # smelt: ignore[layout/misplaced-static-helper] -- intentional static API\n    def run(self): return self.normalize('a')\nBrowser().run()",
        ),
    ],
)
def test_reasoned_suppressions_preserve_deliberate_public_or_static_interfaces(
    tmp_path: Path, code: str, source: str
) -> None:
    outcome = check(_project(tmp_path, source), CheckOptions(select=(code,)))
    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1


MODULE_SYMBOLS_CONFIG = "version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: on}\n"
MODULE_SYMBOLS_SOURCE = "MIN_LENGTH = 8\ntype Payload = str | bytes\ndef _valid(value: Payload): return len(value) >= MIN_LENGTH\n"


def _module_symbols_project(
    root: Path,
    source: str = MODULE_SYMBOLS_SOURCE,
    *,
    config: str = MODULE_SYMBOLS_CONFIG,
) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/models.py": source,
        },
    )


def test_module_symbol_review_is_opt_in_and_supports_cli_selection(
    tmp_path: Path,
) -> None:
    root = _module_symbols_project(
        tmp_path, config="version: 5\nproject: {root_packages: [app]}\n"
    )
    assert violations(root) == []
    assert [
        item.code
        for item in violations(
            root, CheckOptions(select=("visibility/prefer-private-symbol",))
        )
    ] == ["visibility/prefer-private-symbol", "visibility/prefer-private-symbol"]


def test_findings_expose_scope_locations_and_collision_safe_names(
    tmp_path: Path,
) -> None:
    root = _module_symbols_project(
        tmp_path, "_MIN_LENGTH = 2\n" + MODULE_SYMBOLS_SOURCE
    )
    constant, alias = violations(root)
    assert (constant.code, constant.path, constant.line, constant.column) == (
        "visibility/prefer-private-symbol",
        "app/models.py",
        2,
        1,
    )
    assert constant.expected is not None
    assert constant.expected["suggested_name"] == "_MIN_LENGTH_internal"
    assert constant.expected["automatic_rename"] is False
    assert (
        "external consumers and arbitrary dynamic access"
        in constant.expected["usage_scope"]["unassessed_consumers"]
    )
    assert alias.expected is not None
    assert alias.expected["kind"] == "type-alias"
    assert alias.expected["suggested_name"] == "_Payload"
    assert (
        root / "app/models.py"
    ).read_text() == "_MIN_LENGTH = 2\n" + MODULE_SYMBOLS_SOURCE


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(
            {"app/caller.py": "from app.models import MIN_LENGTH, Payload"},
            id="direct-import",
        ),
        pytest.param(
            {"app/caller.py": "import app.models as models\nconsume(models)"},
            id="module-escape",
        ),
        pytest.param({"app/caller.py": "from app.models import *"}, id="star-import"),
        pytest.param(
            {"tests/test_models.py": "from app.models import MIN_LENGTH, Payload"},
            id="test-import",
        ),
        pytest.param(
            {
                "app/__init__.py": "from .models import MIN_LENGTH, Payload as PublicPayload"
            },
            id="public-reexport",
        ),
        pytest.param(
            {
                "app/api.py": "from .models import MIN_LENGTH as LIMIT, Payload as Value",
                "app/caller.py": "from .api import LIMIT, Value",
            },
            id="transitive-alias",
        ),
    ],
)
def test_imports_tests_facades_and_escaped_modules_preserve_names(
    tmp_path: Path, extra: dict[str, str]
) -> None:
    root = _module_symbols_project(tmp_path)
    write_project(root, extra)
    assert violations(root) == []


LITERAL_NAME_TESTS = [
    pytest.param("def test_run(): assert getattr(models, '{name}')", id="getattr"),
    pytest.param("def test_run(): assert hasattr(models, '{name}')", id="hasattr"),
    pytest.param("def test_run(): setattr(models, '{name}', 1)", id="setattr"),
    pytest.param("def test_run(): delattr(models, '{name}')", id="delattr"),
    pytest.param(
        "def test_run(monkeypatch): monkeypatch.setattr(models, '{name}', 1)",
        id="monkeypatch-setattr",
    ),
    pytest.param(
        "def test_run(monkeypatch): monkeypatch.delattr(models, '{name}')",
        id="monkeypatch-delattr",
    ),
    pytest.param(
        "def test_run(monkeypatch): monkeypatch.setattr(target=models, name='{name}', value=1)",
        id="monkeypatch-keywords",
    ),
    pytest.param(
        "def test_run(monkeypatch):\n    with monkeypatch.context() as patched:\n        patched.setattr(models, '{name}', 1)",
        id="monkeypatch-context",
    ),
    pytest.param(
        "from unittest.mock import patch\n@patch.object(models, '{name}', 1)\ndef test_run(): pass",
        id="patch-object",
    ),
    pytest.param(
        "def test_run(mocker): mocker.patch.object(target=models, attribute='{name}')",
        id="mocker-patch-object",
    ),
]


@pytest.mark.parametrize(
    "imported", ["from app import models", "import app.models as models"]
)
@pytest.mark.parametrize("source", LITERAL_NAME_TESTS)
def test_literal_attribute_name_counts_as_use_of_that_name_only(
    tmp_path: Path, imported: str, source: str
) -> None:
    root = _module_symbols_project(tmp_path)
    test = f"{imported}\n{source.format(name='MIN_LENGTH')}\n"
    write_project(root, {"tests/test_models.py": test})
    [finding] = violations(root)
    assert finding.expected is not None
    assert finding.expected["member"] == "Payload"


@pytest.mark.parametrize(
    "use",
    [
        pytest.param("print(models)", id="module-value"),
        pytest.param("getattr(models, name)", id="computed-getattr"),
        pytest.param("getattr(models, '__dict__')", id="namespace"),
        pytest.param("getattr(models, 'MIN_LENGTH', models)", id="module-default"),
        pytest.param("monkeypatch.setattr(models, name, 1)", id="computed-patch"),
        pytest.param("monkeypatch.setattr(models, *name)", id="unpacked-patch"),
        pytest.param("monkeypatch.setitem(models, 'MIN_LENGTH', 1)", id="other-call"),
        pytest.param("patch.object(models, name)", id="computed-patch-object"),
    ],
)
def test_module_whose_used_names_are_unknown_preserves_all_names(
    tmp_path: Path, use: str
) -> None:
    root = _module_symbols_project(tmp_path)
    test = f"from app import models\ndef test_run(name, monkeypatch, patch): {use}\n"
    write_project(root, {"tests/test_models.py": test})
    assert violations(root) == []


@pytest.mark.parametrize(
    "use",
    [
        "monkeypatch.setattr(Browser, 'emit', None)",
        "patch.object(Browser, 'emit')",
    ],
)
def test_method_patched_by_name_counts_as_external_use(
    tmp_path: Path, use: str
) -> None:
    root = _project(
        tmp_path,
        "class Browser:\n    def emit(self): pass\n    def flush(self): pass\n    def run(self): self.emit(); self.flush()\nBrowser().run()",
    )
    test = f"from app.browser import Browser\ndef test_run(monkeypatch, patch): {use}\n"
    write_project(root, {"tests/test_browser.py": test})
    [finding] = violations(root)
    assert finding.expected is not None
    assert finding.expected["member"] == "flush"


def test_exports_and_package_initializer_definitions_preserve_names(
    tmp_path: Path,
) -> None:
    root = _module_symbols_project(
        tmp_path, "__all__ = ['MIN_LENGTH', 'Payload']\n" + MODULE_SYMBOLS_SOURCE
    )
    write_project(root, {"app/__init__.py": MODULE_SYMBOLS_SOURCE})
    assert violations(root) == []


def test_public_field_alias_is_retained_while_internal_constant_is_reviewed(
    tmp_path: Path,
) -> None:
    root = _module_symbols_project(
        tmp_path,
        "MIN_LENGTH = 8\ntype SecretValue = str | bytes\nclass Secret:\n    value: SecretValue\n    def valid(self): return len(self.value) >= MIN_LENGTH\n",
    )
    findings = violations(root)
    assert [
        item.expected["member"]
        for item in findings
        if item.expected and "member" in item.expected
    ] == ["MIN_LENGTH"]


def test_package_override_and_reasoned_suppression_are_respected(
    tmp_path: Path,
) -> None:
    root = _module_symbols_project(
        tmp_path,
        "MIN_LENGTH = 8  # smelt: ignore[visibility/prefer-private-symbol] -- Supported external constant.\ndef _valid(value): return len(value) >= MIN_LENGTH\n",
        config=MODULE_SYMBOLS_CONFIG
        + "overrides:\n  legacy:\n    match: app.legacy\n    rules: {visibility/prefer-private-symbol: off}\n",
    )
    write_project(root, {"app/legacy/models.py": MODULE_SYMBOLS_SOURCE})
    assert violations(root) == []


ATTRIBUTES_CONFIG = """version: 5
project: {root_packages: [app]}
rules: {visibility/prefer-private-symbol: on}
"""
ATTRIBUTES_MODULE_BOUNDARY = "style: {public_attribute_boundary: module}\n"
ATTRIBUTES_SOURCE = """class Readiness:
    def __init__(self, initial=None, ongoing=None):
        self.initial = initial
        self.ongoing = ongoing
        self.options = None
    async def select(self, context):
        return self.initial if context.stage == 'initial' else self.ongoing
"""


def _attributes_project(tmp_path: Path, source: str = ATTRIBUTES_SOURCE) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": ATTRIBUTES_CONFIG,
            "app/__init__.py": "",
            "app/readiness.py": source,
            "app/consumer.py": "def consume(value): return value.options",
        },
    )


def _attributes(root: Path, options: CheckOptions | None = None) -> list[Violation]:
    findings = violations(root, options) if options else violations(root)
    return [item for item in findings if "attribute" in (item.expected or {})]


def _test_functions(root: Path, options: CheckOptions | None = None) -> list[Violation]:
    findings = violations(root, options) if options else violations(root)
    return [
        item
        for item in findings
        if "function" in (item.expected or {})
        and "test_references" in (item.expected or {})
    ]


def test_internal_state_is_reported_at_its_declaration(tmp_path: Path) -> None:
    findings = _attributes(_attributes_project(tmp_path))
    assert [(v.code, v.path, v.line, v.column) for v in findings] == [
        ("visibility/prefer-private-symbol", "app/readiness.py", 3, 9),
        ("visibility/prefer-private-symbol", "app/readiness.py", 4, 9),
    ]
    first = findings[0]
    assert first.source_module == "app.readiness"
    assert first.target_module == "app.readiness.Readiness.initial"
    assert first.expected is not None
    assert first.expected["attribute"] == "initial"
    assert first.expected["class"] == "Readiness"
    assert first.expected["kind"] == "instance-attribute"
    assert first.expected["suggested_name"] == "_initial"
    assert first.expected["boundary"] == "class"
    assert first.expected["internal_references"] == [3, 7]
    assert first.expected["automatic_rename"] is False
    assert (
        "external consumers and arbitrary dynamic access"
        in first.expected["usage_scope"]["unassessed_consumers"]
    )


@pytest.mark.parametrize(
    "declaration", ["initial = 1", "initial: int = 1", "initial: int"]
)
def test_class_data_declarations_are_reviewed(tmp_path: Path, declaration: str) -> None:
    [finding] = _attributes(
        _attributes_project(tmp_path, f"class Readiness:\n    {declaration}")
    )
    assert (finding.line, finding.column) == (2, 5)
    assert finding.expected is not None
    assert finding.expected["kind"] == "class-attribute"


@pytest.mark.parametrize(
    "consumer",
    [
        "def consume(value): return value.initial",
        "def consume(value): value.initial = 1",
        "def consume(value): del value.initial",
        "def consume(value): return getattr(value, 'initial')",
        "def consume(value): return hasattr(value, 'initial')",
        "def consume(value): setattr(value, 'initial', 1)",
        "def consume(value): delattr(value, 'initial')",
        "class Other:\n    def read(self): return self.initial",
        "from .readiness import Readiness as R\nvalue = R().initial",
    ],
)
@pytest.mark.parametrize("path", ["app/other.py", "tests/test_readiness.py"])
def test_any_external_access_preserves_visibility(
    tmp_path: Path, consumer: str, path: str
) -> None:
    root = _attributes_project(
        tmp_path, "class Readiness:\n    def __init__(self): self.initial = 1"
    )
    write_project(root, {path: consumer})
    assert _attributes(root) == []
    write_project(root, {"smelt.yml": ATTRIBUTES_CONFIG + ATTRIBUTES_MODULE_BOUNDARY})
    assert _attributes(root) == []


def test_external_access_in_the_defining_module_is_preserved(tmp_path: Path) -> None:
    root = _attributes_project(
        tmp_path, "class Readiness:\n    initial = 1\nvalue = Readiness.initial"
    )
    assert _attributes(root) == []


@pytest.mark.parametrize(
    "consumer",
    [
        "def read(value: Readiness): return value.initial",
        "class Reset:\n    def run(self, value: Readiness): value.initial = 2",
    ],
)
def test_module_boundary_reviews_same_module_accesses(
    tmp_path: Path, consumer: str
) -> None:
    root = _attributes_project(
        tmp_path,
        f"class Readiness:\n    def __init__(self): self.initial = 1\n\n{consumer}",
    )
    assert _attributes(root) == []
    write_project(root, {"smelt.yml": ATTRIBUTES_CONFIG + ATTRIBUTES_MODULE_BOUNDARY})
    [finding] = _attributes(root)
    assert (finding.code, finding.path, finding.line) == (
        "visibility/prefer-private-symbol",
        "app/readiness.py",
        2,
    )
    assert finding.expected is not None
    assert finding.expected["boundary"] == "module"
    assert finding.expected["suggested_name"] == "_initial"
    assert finding.hint is not None
    assert "update same-module reads and writes" in finding.hint


def test_module_boundary_can_be_overridden_by_package(tmp_path: Path) -> None:
    root = _attributes_project(
        tmp_path, "class Readiness:\n    initial = 1\nvalue = Readiness.initial"
    )
    write_project(
        root,
        {
            "smelt.yml": """version: 5
project: {root_packages: [app]}
style:
  public_attribute_boundary: module
overrides:
  api:
    match: app.api
    style:
      public_attribute_boundary: class
""",
            "app/api/__init__.py": "",
            "app/api/client.py": "class Client:\n    ready = True\nflag = Client.ready",
        },
    )
    assert [(v.code, v.path) for v in _attributes(root)] == [
        ("visibility/prefer-private-symbol", "app/readiness.py")
    ]


@pytest.mark.parametrize(
    "source",
    [
        "@dataclass\nclass Readiness:\n    initial: int = 1",
        "class Readiness(BaseModel):\n    initial: int = 1",
        "class Readiness(Plugin):\n    def __init__(self): self.initial = 1",
        "class Readiness:\n    initial = 1\nclass Child(Readiness): pass",
        "class Readiness(metaclass=Meta):\n    initial = 1",
        "class Readiness:\n    __slots__ = ('initial',)\n    def __init__(self): self.initial = 1",
        "class Readiness:\n    def __getattr__(self, name): return 1\n    initial = 1",
        "class Readiness:\n    @property\n    def initial(self): return 1",
        "class Readiness:\n    initial = descriptor()",
        "class Readiness:\n    initial = descriptor\n    def __init__(self): self.initial = 1",
        "class Readiness:\n    def __init__(self): self._initial = 1",
        "class Readiness:\n    @staticmethod\n    def create(other): other.initial = 1",
        "class Readiness:\n    def run(self):\n        self = other\n        self.initial = 1",
        "class Readiness:\n    initial = 1\nReadiness = replacement",
    ],
)
def test_uncertain_contracts_and_non_fields_are_preserved(
    tmp_path: Path, source: str
) -> None:
    assert _attributes(_attributes_project(tmp_path, source)) == []


@pytest.mark.parametrize(
    "facade",
    [
        "from .readiness import Readiness",
        "from .aliases import PublicReadiness as Exported\n__all__ = ['Exported']",
    ],
)
def test_public_facades_preserve_data_contracts(tmp_path: Path, facade: str) -> None:
    root = _attributes_project(tmp_path)
    write_project(
        root,
        {
            "app/__init__.py": facade,
            "app/aliases.py": "from .readiness import Readiness as PublicReadiness",
        },
    )
    assert _attributes(root) == []
    write_project(root, {"smelt.yml": ATTRIBUTES_CONFIG + ATTRIBUTES_MODULE_BOUNDARY})
    assert _attributes(root) == []


def test_explicit_exports_preserve_data_contracts(tmp_path: Path) -> None:
    assert (
        _attributes(
            _attributes_project(
                tmp_path, "__all__ = ['Readiness']\n" + ATTRIBUTES_SOURCE
            )
        )
        == []
    )


def test_repeated_writes_custom_receiver_and_name_collisions(tmp_path: Path) -> None:
    root = _attributes_project(
        tmp_path,
        "class Readiness:\n    def __init__(this, /):\n        this.initial: int = 1\n        this._initial = 0\n        this._initial_internal = 0\n    def reset(this): this.initial = 2",
    )
    [finding] = _attributes(root)
    assert finding.line == 3
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_initial_internal_2"
    assert finding.expected["internal_references"] == [3, 6]
    write_project(
        root,
        {
            "app/readiness.py": "class Readiness:\n    def __init__(self): self._initial = 1"
        },
    )
    assert _attributes(root) == []


@pytest.mark.parametrize(
    ("style", "consumer"),
    [
        ("", ""),
        (
            ATTRIBUTES_MODULE_BOUNDARY,
            "\ndef read(value: Readiness): return value.initial",
        ),
    ],
)
def test_test_only_attributes_have_one_finding_with_test_evidence(
    tmp_path: Path, style: str, consumer: str
) -> None:
    root = _attributes_project(tmp_path, "class Readiness:\n    initial = 1" + consumer)
    config = ATTRIBUTES_CONFIG + style
    write_project(
        root,
        {
            "smelt.yml": config,
            "tests/test_readiness.py": "from app.readiness import Readiness\ndef test_initial(): assert Readiness().initial == 1",
        },
    )
    assert [v.code for v in _attributes(root)] == ["visibility/prefer-private-symbol"]
    write_project(
        root, {"smelt.yml": config + "tests: {quality_exclude: ['tests/**']}\n"}
    )
    assert _attributes(root) == []


@pytest.mark.parametrize(
    "selection",
    ["visibility/prefer-private-symbol", "visibility"],
)
def test_rule_is_opt_in_and_supports_explicit_selection(
    tmp_path: Path, selection: str
) -> None:
    root = _attributes_project(tmp_path, "class Readiness:\n    initial = 1")
    write_project(
        root,
        {
            "smelt.yml": ATTRIBUTES_CONFIG.replace(
                "rules: {visibility/prefer-private-symbol: on}", ""
            )
        },
    )
    assert _attributes(root) == []
    assert [v.code for v in _attributes(root, CheckOptions(select=(selection,)))] == [
        "visibility/prefer-private-symbol"
    ]


def test_package_override_and_reasoned_suppression(tmp_path: Path) -> None:
    source = "class Readiness:\n    initial = 1"
    root = _attributes_project(tmp_path, source)
    write_project(
        root,
        {
            "smelt.yml": ATTRIBUTES_CONFIG
            + "overrides:\n  api:\n    match: app\n    rules: {visibility/prefer-private-symbol: off}\n"
        },
    )
    assert (
        _attributes(root, CheckOptions(select=("visibility/prefer-private-symbol",)))
        == []
    )
    write_project(
        root,
        {
            "smelt.yml": ATTRIBUTES_CONFIG,
            "app/readiness.py": source
            + "  # smelt: ignore[visibility/prefer-private-symbol] -- public diagnostic API\n",
        },
    )
    outcome = check(root)
    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1
    write_project(root, {"app/readiness.py": source})
    assert len(_attributes(root)) == 1


PUBLIC_ATTRIBUTES_CONFIG = """version: 5
project: {root_packages: [app]}
rules: {visibility/prefer-private-symbol: on}
"""
PUBLIC_ATTRIBUTES_SOURCE = """class Worker:
    def __init__(self):
        self.pending = []
    def run(self):
        self.pending.clear()
"""
PUBLIC_ATTRIBUTES_TEST = """from app.worker import Worker
def test_run():
    worker = Worker()
    worker.run()
    assert worker.pending == []
"""


def _public_attributes_project(
    tmp_path: Path,
    source: str = PUBLIC_ATTRIBUTES_SOURCE,
    test: str = PUBLIC_ATTRIBUTES_TEST,
    config: str = PUBLIC_ATTRIBUTES_CONFIG,
) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/worker.py": source,
            "tests/test_worker.py": test,
        },
    )


def test_public_instance_state_is_not_justified_by_a_test_read(tmp_path: Path) -> None:
    [finding] = _attributes(_public_attributes_project(tmp_path))
    assert (finding.code, finding.path, finding.line, finding.column) == (
        "visibility/prefer-private-symbol",
        "app/worker.py",
        3,
        9,
    )
    assert finding.source_module == "app.worker"
    assert finding.target_module == "app.worker.Worker.pending"
    assert finding.expected == {
        "class": "Worker",
        "attribute": "pending",
        "kind": "instance-attribute",
        "suggested_name": "_pending",
        "boundary": "class",
        "internal_references": [3, 5],
        "test_references": [{"path": "tests/test_worker.py", "line": 5}],
        "automatic_rename": False,
        "usage_scope": {
            "root_packages": ["app"],
            "source_roots": ["."],
            "test_roots": ["tests"],
            "excluded_paths": [],
            "unassessed_consumers": [
                "excluded files (including maintainer scripts)",
                "files outside selected packages and roots",
                "external consumers and arbitrary dynamic access",
            ],
        },
    }


@pytest.mark.parametrize(
    "test",
    [
        pytest.param(
            "from app.worker import Worker as W\ndef test_run(): assert W().pending == []",
            id="class-alias",
        ),
        pytest.param(
            "import app.worker as w\ndef test_run(): assert w.Worker().pending == []",
            id="module-alias",
        ),
        pytest.param(
            "from app.worker import Worker\ndef test_run(worker: Worker): assert worker.pending == []",
            id="annotated-parameter",
        ),
        pytest.param(
            "from app.worker import Worker\ndef test_run(worker: 'Worker'): assert worker.pending == []",
            id="forward-annotation",
        ),
        pytest.param(
            "import pytest\nfrom app.worker import Worker\n@pytest.fixture\ndef worker(): return Worker()\ndef test_run(worker): assert worker.pending == []",
            id="fixture-return",
        ),
        pytest.param(
            "from app.worker import Worker\ndef test_run():\n    worker = Worker()\n    alias = worker\n    assert alias.pending == []",
            id="local-alias",
        ),
    ],
)
def test_known_constructor_annotation_fixture_and_alias_reads(
    tmp_path: Path, test: str
) -> None:
    [finding] = _attributes(_public_attributes_project(tmp_path, test=test))
    assert finding.expected is not None
    assert finding.expected["attribute"] == "pending"


def test_facade_and_conftest_fixture_provenance_are_resolved(tmp_path: Path) -> None:
    root = _public_attributes_project(
        tmp_path, test="def test_run(worker): assert worker.pending == []"
    )
    write_project(
        root,
        {
            "app/aliases.py": "from .worker import Worker as PublicWorker",
            "tests/conftest.py": "import pytest\nfrom app.aliases import PublicWorker as W\n@pytest.fixture\ndef worker(): yield W()",
        },
    )
    [finding] = _attributes(root)
    assert finding.target_module == "app.worker.Worker.pending"


@pytest.mark.parametrize(
    ("facade", "exported"),
    [
        ("from .worker import Worker", True),
        (
            "from .worker import Worker as PublicWorker\n__all__ = ['PublicWorker']",
            True,
        ),
        ("from .worker import Worker\n__all__ = []", False),
        ("from .worker import Worker as _Worker", False),
    ],
)
def test_facade_exported_classes_keep_their_public_data_api(
    tmp_path: Path, facade: str, exported: bool
) -> None:
    root = _public_attributes_project(tmp_path)
    (root / "app/__init__.py").write_text(facade, encoding="utf-8")

    assert (not _attributes(root)) is exported


def test_explicitly_exported_class_keeps_its_data_api(tmp_path: Path) -> None:
    root = _public_attributes_project(
        tmp_path, source="__all__ = ['Worker']\n" + PUBLIC_ATTRIBUTES_SOURCE
    )

    assert _attributes(root) == []


@pytest.mark.parametrize(
    "declaration", ["pending = None", "pending: int = 0", "pending: int"]
)
def test_simple_class_attributes(tmp_path: Path, declaration: str) -> None:
    [finding] = _attributes(
        _public_attributes_project(
            tmp_path,
            source=f"class Worker:\n    {declaration}",
            test="from app.worker import Worker as W\ndef test_run(): assert W.pending is not None",
        )
    )
    assert finding.line == 2
    assert finding.expected is not None
    assert finding.expected["kind"] == "class-attribute"


@pytest.mark.parametrize(
    "consumer",
    [
        "from app.worker import Worker\nvalue = Worker().pending",
        "def consume(worker): return worker.pending",
        "def consume(worker): worker.pending = []",
        "def consume(worker): return getattr(worker, 'pending')",
        "class Other:\n    def run(self): return self.pending",
    ],
)
def test_possible_production_access_preserves_public_attributes(
    tmp_path: Path, consumer: str
) -> None:
    root = _public_attributes_project(tmp_path)
    write_project(root, {"app/consumer.py": consumer})
    assert _attributes(root) == []


def test_child_object_reads_do_not_count_as_reads_on_the_parent(tmp_path: Path) -> None:
    [finding] = _attributes(
        _public_attributes_project(
            tmp_path,
            source="class Worker:\n    def __init__(self):\n        self.pending = queue()\n        self.count = 0",
            test="from app.worker import Worker\ndef test_run(): assert Worker().pending.count == 0",
        )
    )
    assert finding.expected is not None
    assert finding.expected["attribute"] == "pending"


def test_production_access_outside_the_class_in_its_own_module_preserves_it(
    tmp_path: Path,
) -> None:
    assert (
        _attributes(
            _public_attributes_project(
                tmp_path, source=PUBLIC_ATTRIBUTES_SOURCE + "value = Worker().pending"
            )
        )
        == []
    )


@pytest.mark.parametrize(
    "test",
    [
        "class Fake:\n    pending = []\ndef test_run(): assert Fake().pending == []",
        "from app.worker import Worker\ndef test_run(Worker): assert Worker().pending == []",
        "from app.worker import Worker\ndef test_run():\n    worker = Worker()\n    worker = fake\n    assert worker.pending == []",
        "def test_run(worker): assert worker.pending == []",
        "from app.worker import Worker\ndef test_run(): Worker().run()",
        "from app.worker import Worker\ndef test_run(): Worker().pending = []",
        "from app.worker import Worker\ndef test_run(): assert unknown_factory().pending == []",
    ],
)
def test_unknown_shadowed_fake_and_write_only_test_receivers_are_excluded(
    tmp_path: Path, test: str
) -> None:
    findings = _attributes(_public_attributes_project(tmp_path, test=test))
    assert [
        item for item in findings if (item.expected or {}).get("test_references")
    ] == []


@pytest.mark.parametrize(
    "source",
    [
        "@dataclass\nclass Worker:\n    pending: int = 0",
        "class Worker(Base):\n    def __init__(self): self.pending = []",
        "class Worker:\n    def __init__(self): self.pending = []\nclass Child(Worker): pass",
        "class Worker(metaclass=Meta):\n    pending = 0",
        "class Worker:\n    __slots__ = ('pending',)\n    def __init__(self): self.pending = []",
        "class Worker:\n    def __getattr__(self, name): return []\n    def __init__(self): self.pending = []",
        "class Worker:\n    @property\n    def pending(self): return []",
        "class Worker:\n    pending = descriptor()",
        "class Worker:\n    pending = descriptor\n    def __init__(self): self.pending = []",
        "class Worker:\n    @staticmethod\n    def build(other): other.pending = []",
        "class Worker:\n    def build(self):\n        def nested(other): other.pending = []",
        "class Worker:\n    def build(self):\n        self = other\n        self.pending = []",
        "class Worker:\n    def pending(self): return []",
        "class Worker:\n    def __init__(self): self._pending = []",
        "class Worker:\n    def __init__(self): self.pending = []\nWorker = replacement",
    ],
)
def test_uncertain_class_contracts_and_non_fields_are_preserved(
    tmp_path: Path, source: str
) -> None:
    assert _attributes(_public_attributes_project(tmp_path, source=source)) == []


def test_annotated_field_custom_receiver_and_existing_private_name(
    tmp_path: Path,
) -> None:
    [finding] = _attributes(
        _public_attributes_project(
            tmp_path,
            source="class Worker:\n    def __init__(this, /):\n        this.pending: list = []\n        this._pending = []\n        this._pending_internal = []",
        )
    )
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_pending_internal_2"


def test_multiple_writes_and_tests_produce_one_finding_with_sorted_evidence(
    tmp_path: Path,
) -> None:
    root = _public_attributes_project(
        tmp_path,
        source=PUBLIC_ATTRIBUTES_SOURCE + "    def reset(self): self.pending = []\n",
    )
    write_project(
        root,
        {
            "tests/test_a.py": "from app.worker import Worker\ndef test_state(): assert Worker().pending == []"
        },
    )
    [finding] = _attributes(root)
    assert finding.line == 3
    assert finding.expected is not None
    assert finding.expected["test_references"] == [
        {"path": "tests/test_a.py", "line": 2},
        {"path": "tests/test_worker.py", "line": 5},
    ]


@pytest.mark.parametrize(
    ("policy", "options"),
    [
        ("", CheckOptions()),
        (
            "rules: {visibility/prefer-private-symbol: off}",
            CheckOptions(select=("ALL",)),
        ),
        (
            "rules: {visibility/prefer-private-symbol: off}",
            CheckOptions(),
        ),
        (
            "rules: {visibility/prefer-private-symbol: on}\ntests: {quality_exclude: ['tests/**']}",
            CheckOptions(),
        ),
    ],
)
def test_rule_selection_and_test_quality_exclusions(
    tmp_path: Path, policy: str, options: CheckOptions
) -> None:
    root = _public_attributes_project(
        tmp_path, config=f"version: 5\nproject: {{root_packages: [app]}}\n{policy}"
    )
    assert not any(
        finding.code == "visibility/prefer-private-symbol"
        for finding in _attributes(root, options)
    )


@pytest.mark.parametrize(
    "selection", ["visibility/prefer-private-symbol", "visibility"]
)
def test_explicit_rule_and_family_selection(tmp_path: Path, selection: str) -> None:
    root = _public_attributes_project(
        tmp_path, config="version: 5\nproject: {root_packages: [app]}\n"
    )
    [finding] = _attributes(root, CheckOptions(select=(selection,)))
    assert finding.code == "visibility/prefer-private-symbol"


def test_related_public_use_rules_share_evidence_without_duplicate_findings(
    tmp_path: Path,
) -> None:
    root = _public_attributes_project(
        tmp_path,
        source="""def helper(): return 1
class Worker:
    def __init__(self): self.pending = []
    def emit(self): return helper()
    @staticmethod
    def normalize(value): return value
    def run(self):
        self.pending.append(self.emit())
        return self.normalize(len(self.pending))
""",
        test="""from app.worker import Worker, helper
def test_run():
    worker = Worker()
    assert worker.run() == 1
    assert worker.pending == [1]
    assert helper() == 1
""",
        config="version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: on, layout/misplaced-static-helper: on}\n",
    )
    assert sorted(finding.code for finding in violations(root)) == [
        "layout/misplaced-static-helper",
        "visibility/prefer-private-symbol",
        "visibility/prefer-private-symbol",
        "visibility/prefer-private-symbol",
    ]


def test_reasoned_suppression_with_rule_enabled(tmp_path: Path) -> None:
    root = _public_attributes_project(
        tmp_path,
        source=PUBLIC_ATTRIBUTES_SOURCE.replace(
            "self.pending = []",
            "self.pending = []  # smelt: ignore[visibility/prefer-private-symbol] -- supported diagnostic API",
        ),
        config=PUBLIC_ATTRIBUTES_CONFIG,
    )
    outcome = check(root)
    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1
    write_project(root, {"app/worker.py": PUBLIC_ATTRIBUTES_SOURCE})
    [finding] = _attributes(root)
    assert finding.rule == "visibility/prefer-private-symbol"


def test_custom_roots_and_private_state_observed_through_public_behavior(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_ATTRIBUTES_CONFIG.replace(
                "root_packages: [app]",
                "root_packages: [app], source_roots: [src], test_roots: [spec]",
            ),
            "src/app/__init__.py": "",
            "src/app/worker.py": PUBLIC_ATTRIBUTES_SOURCE,
            "spec/test_worker.py": PUBLIC_ATTRIBUTES_TEST,
        },
    )
    [finding] = _attributes(root)
    assert finding.path == "src/app/worker.py"
    write_project(
        root,
        {
            "src/app/worker.py": PUBLIC_ATTRIBUTES_SOURCE.replace(
                "pending", "_pending"
            ),
            "spec/test_worker.py": "from app.worker import Worker\ndef test_run(): assert Worker().run() is None",
        },
    )
    assert _attributes(root) == []


PUBLIC_FUNCTIONS_CONFIG = "\nversion: 5\nproject:\n  root_packages:\n  - app\nrules:\n  visibility/prefer-private-symbol: on\n"


def test_excluded_script_callers_are_explicitly_unassessed(tmp_path: Path) -> None:
    config = PUBLIC_FUNCTIONS_CONFIG.replace(
        "  root_packages:", "  exclude: ['scripts/**']\n  root_packages:"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/service.py": "def helper(): return 1\n",
            "tests/test_service.py": "from app.service import helper\ndef test_run(): assert helper() == 1\n",
            "scripts/generate.py": "from app.service import helper\nhelper()\n",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.expected is not None
    scope = finding.expected["usage_scope"]
    assert scope["excluded_paths"] == ["scripts/**"]
    assert "among analyzed modules" in finding.message
    assert finding.hint is not None
    assert "maintainer scripts" in str(scope["unassessed_consumers"])
    assert finding.hint.startswith("Unless public by design, remove it or add")
    assert (
        (tmp_path / "scripts/generate.py")
        .read_text(encoding="utf-8")
        .startswith("from app.service")
    )


def test_async_gesture_helper_used_locally_and_only_exposed_to_tests(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": """
                async def drag_gesture(tab):
                    await tab.move()

                async def drag(tab):
                    await drag_gesture(tab)
                    await drag_gesture(tab)
            """,
            "tests/test_mouse.py": "from app.mouse import drag_gesture\nasync def test_drag(tab): await drag_gesture(tab)",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert (finding.code, finding.path, finding.line) == (
        "visibility/prefer-private-symbol",
        "app/mouse.py",
        1,
    )
    assert finding.source_module == "app.mouse"
    assert finding.expected == {
        "function": "drag_gesture",
        "suggested_name": "_drag_gesture",
        "observed_usage": "internal-and-tests",
        "internal_references": [5, 6],
        "test_references": [{"path": "tests/test_mouse.py", "line": 1}],
        "usage_scope": {
            "root_packages": ["app"],
            "source_roots": ["."],
            "test_roots": ["tests"],
            "excluded_paths": [],
            "unassessed_consumers": [
                "excluded files (including maintainer scripts)",
                "files outside selected packages and roots",
                "external consumers and arbitrary dynamic access",
            ],
        },
    }
    assert finding.hint is not None
    assert "test its public caller" in finding.hint


@pytest.mark.parametrize(
    "test_source",
    [
        "from app.mouse import helper as gesture\ndef test_drag(): gesture()",
        "import app.mouse as mouse\ndef test_drag(): mouse.helper()",
        "import app.mouse\ndef test_drag(): app.mouse.helper()",
        "from app import mouse as m\ndef test_drag(): m.helper()",
        "def test_drag():\n    from app.mouse import helper\n    helper()",
    ],
)
def test_direct_and_module_aliased_test_access(
    tmp_path: Path, test_source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "def helper(): pass",
            "tests/test_mouse.py": test_source,
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_helper"


@pytest.mark.parametrize(
    "production_source",
    [
        "from app.mouse import helper",
        "from .mouse import helper as gesture\ndef run(): gesture()",
        "import app.mouse as m\ndef run(): m.helper()",
        "import app.mouse\ndef run(): app.mouse.helper()",
        "from app import mouse\ndef run(): mouse.helper()",
        "from app.mouse import *",
        "from app import mouse\nalias = mouse\ndef run(): alias.helper()",
        "import app.mouse as m\ndef run(name): return getattr(m, name)",
        "import app as package\ndef run(): return consume(package)",
        "import app.mouse as m\ndef run(): m.helper()\ndef unrelated():\n    import other as m\n    m.run()",
    ],
)
def test_production_consumers_exports_and_escaped_modules_preserve_visibility(
    tmp_path: Path, production_source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "def helper(): pass",
            "app/consumer.py": production_source,
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    assert _test_functions(tmp_path) == []


@pytest.mark.parametrize(
    "production_source",
    [
        "from app import mouse\ndef run(): mouse.drag()",
        "import app.mouse as m\ndef run(): m.drag()",
        "import app.mouse\ndef run(): app.mouse.drag()",
    ],
)
def test_using_public_caller_does_not_make_its_helper_public(
    tmp_path: Path, production_source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "def helper(): pass\ndef drag(): helper()",
            "app/consumer.py": production_source,
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.expected is not None
    assert finding.expected["function"] == "helper"


@pytest.mark.parametrize(
    "source",
    [
        "__all__ = ['helper']\ndef helper(): pass",
        "__all__: tuple[str, ...] = ('helper',)\ndef helper(): pass",
        "__all__ = []\n__all__ += ['helper']\ndef helper(): pass",
        "__all__ = make_exports()\ndef helper(): pass",
        "__all__ = []\n__all__.append('helper')\ndef helper(): pass",
        "@register\ndef helper(): pass",
        "class Service:\n    def helper(self): pass",
        "def outer():\n    def helper(): pass\n    return helper",
        "def helper(): pass\nhelper = replacement",
        "def helper(): pass\nif condition:\n    def helper(): pass",
    ],
)
def test_explicit_apis_and_uncertain_definitions_are_excluded(
    tmp_path: Path, source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": source,
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    assert _test_functions(tmp_path) == []


def test_exports_of_other_functions_do_not_hide_internal_helpers(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "__all__ = ['drag']\ndef helper(): pass\ndef drag(): helper()",
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.line == 2


@pytest.mark.parametrize("name", ["_helper", "__helper__"])
def test_private_and_dunder_functions_are_excluded(tmp_path: Path, name: str) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": f"def {name}(): pass",
            "tests/test_mouse.py": f"from app.mouse import {name}",
        },
    )
    assert _test_functions(tmp_path) == []


@pytest.mark.parametrize(
    "test_source",
    [
        "def helper(): pass\ndef test_drag(): helper()",
        "from app import mouse\ndef test_drag(mouse): mouse.helper()",
        "import app.mouse as m\ndef test_drag():\n    m = fake\n    m.helper()",
        "def test_drag(): pass",
    ],
)
def test_local_fakes_shadowed_receivers_and_untested_functions_are_excluded(
    tmp_path: Path, test_source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "def helper(): pass",
            "tests/test_mouse.py": test_source,
        },
    )
    assert _test_functions(tmp_path) == []


def test_facade_reexports_remain_public(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "from .api import gesture as gesture",
            "app/api.py": "from .mouse import helper as gesture",
            "app/mouse.py": "def helper(): pass",
            "tests/test_mouse.py": "from app import gesture\ndef test_drag(): gesture()",
        },
    )
    assert _test_functions(tmp_path) == []


def test_renaming_helper_and_testing_public_behavior_resolves_the_finding(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "__all__ = ['drag']\ndef helper(): return 'moved'\ndef drag(): return helper()",
            "tests/test_mouse.py": "from app.mouse import helper\ndef test_drag(): assert helper() == 'moved'",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_helper"

    write_project(
        tmp_path,
        {
            "app/mouse.py": "__all__ = ['drag']\ndef _helper(): return 'moved'\ndef drag(): return _helper()",
            "tests/test_mouse.py": "from app.mouse import drag\ndef test_drag(): assert drag() == 'moved'",
        },
    )
    assert _test_functions(tmp_path) == []


def test_excluded_production_is_not_mistaken_for_evidence_of_public_use(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\n  exclude:\n  - app/generated/**\nrules:\n  visibility/prefer-private-symbol: on\n",
            "app/__init__.py": "",
            "app/mouse.py": "def helper(): pass",
            "app/generated/consumer.py": "from app.mouse import helper",
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.code == "visibility/prefer-private-symbol"


@pytest.mark.parametrize(
    ("policy", "options"),
    [
        ("", CheckOptions()),
        (
            "rules:\n  visibility/prefer-private-symbol: 'off'\n",
            CheckOptions(select=("ALL",)),
        ),
        (
            "rules: {visibility/prefer-private-symbol: off}\n",
            CheckOptions(),
        ),
        (
            "tests:\n  quality_exclude:\n  - tests/**\nrules:\n  visibility/prefer-private-symbol: on\n",
            CheckOptions(),
        ),
    ],
)
def test_rule_selection_and_test_evidence_exclusions(
    tmp_path: Path, policy: str, options: CheckOptions
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{root_packages: [app]}}\n{policy}",
            "app/__init__.py": "",
            "app/mouse.py": "def helper(): pass",
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    assert not any(
        finding.code == "visibility/prefer-private-symbol"
        for finding in _test_functions(tmp_path, options)
    )


def test_custom_roots_and_deterministic_evidence(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\n  source_roots:\n  - src\n  test_roots:\n  - spec\nrules:\n  visibility/prefer-private-symbol: on\n",
            "src/app/__init__.py": "",
            "src/app/mouse.py": "def helper(): pass",
            "spec/test_b.py": "from app.mouse import helper",
            "spec/test_a.py": "from app.mouse import helper as h\ndef test_drag(): h()",
        },
    )
    outcome = check(tmp_path)
    [finding] = outcome.report.violations
    assert finding.path == "src/app/mouse.py"
    assert finding.expected is not None
    assert finding.expected["test_references"] == [
        {"path": "spec/test_a.py", "line": 1},
        {"path": "spec/test_b.py", "line": 1},
    ]


def test_shared_private_name_suggestion_avoids_an_existing_function(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PUBLIC_FUNCTIONS_CONFIG,
            "app/__init__.py": "",
            "app/mouse.py": "def _helper(): pass\ndef helper(): pass",
            "tests/test_mouse.py": "from app.mouse import helper",
        },
    )
    [finding] = _test_functions(tmp_path)
    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "_helper_internal"


PROGRAM_CONFIG = (
    "version: 5\nproject: {root_packages: [app]}\n"
    "rules: {visibility/prefer-private-symbol: on, complexity/unused-definition: on}\n"
)
PROGRAM_SOURCE = """LIMIT = 3


def parse(text):
    return text.split()[:LIMIT]


def unused():
    return 0


def main():
    print(parse("a b"))


if __name__ == "__main__":
    main()
"""
UNUSED_IN_PROGRAM = ("complexity/unused-definition", "app/demo.py", 8)


def _program(
    tmp_path: Path, files: dict[str, str], source: str = PROGRAM_SOURCE
) -> list[tuple[str, str | None, int | None]]:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": PROGRAM_CONFIG,
            "app/__init__.py": "",
            "app/demo.py": source,
            **files,
        },
    )
    return sorted((item.code, item.path, item.line) for item in violations(root))


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({}, id="no-importer"),
        pytest.param(
            {"tests/test_demo.py": "from app.demo import parse\n"}, id="test-importer"
        ),
    ],
)
def test_program_without_production_importer_keeps_the_names_it_uses_public(
    tmp_path: Path, files: dict[str, str]
) -> None:
    assert _program(tmp_path, files) == [UNUSED_IN_PROGRAM]


@pytest.mark.parametrize(
    ("importer", "lines"),
    [
        pytest.param("from app.demo import main\n", [1, 4], id="from-module"),
        pytest.param("from .demo import main\n", [1, 4], id="relative"),
        pytest.param("import app.demo\n", [1, 4, 12], id="module"),
        pytest.param("from app import demo\n", [1, 4, 12], id="from-package"),
    ],
)
def test_program_that_production_imports_is_reviewed(
    tmp_path: Path, importer: str, lines: list[int]
) -> None:
    found = _program(tmp_path, {"app/service.py": importer})
    assert found == [
        UNUSED_IN_PROGRAM,
        *(("visibility/prefer-private-symbol", "app/demo.py", line) for line in lines),
    ]


def test_program_function_that_only_tests_use_is_still_reported(
    tmp_path: Path,
) -> None:
    source = (
        'def helper():\n    return 1\n\n\nif __name__ == "__main__":\n    print(1)\n'
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": PROGRAM_CONFIG,
            "app/__init__.py": "",
            "app/demo.py": source,
            "tests/test_demo.py": "from app.demo import helper\n",
        },
    )
    [finding] = violations(tmp_path)
    assert "unused outside tests" in finding.message


def test_program_keeps_the_class_boundary_of_its_methods(tmp_path: Path) -> None:
    source = """class Runner:
    def step(self):
        return 1

    def run(self):
        return self.step()


if __name__ == "__main__":
    Runner().run()
"""
    assert _program(tmp_path, {}, source) == [
        ("visibility/prefer-private-symbol", "app/demo.py", 2)
    ]


@pytest.mark.parametrize(
    ("reader", "boundaries"),
    [
        pytest.param(
            "def read(value: Readiness): return value.initial\n", [], id="module-read"
        ),
        pytest.param("", ["class"], id="class-read"),
    ],
)
def test_program_attributes_fall_back_to_the_class_boundary(
    tmp_path: Path, reader: str, boundaries: list[str]
) -> None:
    source = (
        "class Readiness:\n    def __init__(self): self.initial = 1\n"
        "    def ready(self): return self.initial\n\n"
        f'{reader}\nif __name__ == "__main__":\n    Readiness().ready()\n'
    )
    root = _attributes_project(tmp_path, source)
    write_project(root, {"smelt.yml": ATTRIBUTES_CONFIG + ATTRIBUTES_MODULE_BOUNDARY})
    assert [
        (item.expected or {}).get("boundary") for item in _attributes(root)
    ] == boundaries


UNUSED_DEFINITION_CONFIG = (
    "version: 5\nproject: {root_packages: [app]}\n"
    "rules: {complexity/unused-definition: on}\n"
)
UNUSED_DEFINITION_SOURCE = """from dataclasses import dataclass
from enum import Enum
from typing import Protocol

LIMIT = 3
_RETRIES = 2
type Payload = dict[str, int]


class Report:
    def render(self):
        return Report()


@dataclass(frozen=True)
class Record:
    value: int


class Color(Enum):
    RED = 1


class ExportError(Exception):
    pass


class Port(Protocol):
    def send(self) -> None: ...


class Service:
    def run(self):
        return self._emit()

    def _emit(self):
        return self._emit()

    def legacy(self):
        return 1

    @staticmethod
    def _unused_static():
        return 2


def _walk(depth):
    return _walk(depth - 1) if depth else 0


def start():
    return Service().run()
"""


def _unused_project(
    root: Path,
    source: str = UNUSED_DEFINITION_SOURCE,
    extra: dict[str, str] | None = None,
) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": UNUSED_DEFINITION_CONFIG,
            "app/__init__.py": "",
            "app/service.py": source,
            "app/main.py": "from app.service import start\nstart()",
            **(extra or {}),
        },
    )


def _unused(root: Path, options: CheckOptions | None = None) -> list[str]:
    return [
        f"{(item.expected or {})['kind']} {(item.expected or {})['definition']}"
        for item in violations(root, options)
        if item.code == "complexity/unused-definition"
    ]


def test_unused_definitions_are_reported_for_deletion(tmp_path: Path) -> None:
    found = violations(_unused_project(tmp_path))
    assert [(item.code, item.line) for item in found] == [
        ("complexity/unused-definition", line)
        for line in (5, 6, 7, 10, 16, 20, 24, 28, 39, 43, 47)
    ]
    assert _unused(tmp_path) == [
        "constant LIMIT",
        "constant _RETRIES",
        "type-alias Payload",
        "class Report",
        "class Record",
        "class Color",
        "class ExportError",
        "class Port",
        "method Service.legacy",
        "staticmethod Service._unused_static",
        "function _walk",
    ]
    report = found[3]
    assert report.message == "class Report has no observed use"
    assert report.expected is not None
    assert report.expected["visibility"] == "public"
    assert report.expected["automatic_removal"] is False
    assert (
        "external consumers and arbitrary dynamic access"
        in report.expected["usage_scope"]["unassessed_consumers"]
    )
    assert report.hint is not None
    assert report.hint.startswith("Delete it unless")
    assert found[1].expected is not None
    assert found[1].expected["visibility"] == "private"


def test_unused_class_is_one_finding_and_private_methods_need_a_caller(
    tmp_path: Path,
) -> None:
    root = _unused_project(
        tmp_path,
        "class Report:\n    def render(self): return self._format()\n    def _format(self): return 1\n    def _dead(self): return 2\n"
        "class Page:\n    def _dead(self): return 3\nPage()\ndef start(): pass\n",
    )
    assert _unused(root) == ["class Report", "method Page._dead"]


def test_patching_one_name_keeps_other_unused_definitions_reported(
    tmp_path: Path,
) -> None:
    root = _unused_project(
        tmp_path,
        "class Report: pass\ndef legacy(): pass\ndef start(): pass\n",
        {
            "tests/test_service.py": "from app import service\ndef test_run(monkeypatch): monkeypatch.setattr(service, 'Report', None)\n"
        },
    )
    assert _unused(root) == ["function legacy"]


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(
            {"app/consumer.py": "from app.service import Report"}, id="direct-import"
        ),
        pytest.param(
            {"app/consumer.py": "import app.service as service\nservice.Report()"},
            id="module-access",
        ),
        pytest.param(
            {"app/consumer.py": "from app.service import *"}, id="star-import"
        ),
        pytest.param(
            {"tests/test_service.py": "from app.service import Report"},
            id="test-import",
        ),
        pytest.param(
            {
                "app/child.py": "from app.service import Report\nclass Child(Report): pass\nChild()"
            },
            id="subclass",
        ),
        pytest.param(
            {"app/registry.py": "RULES = ['app.service:Report']\nprint(RULES)"},
            id="colon-reference",
        ),
        pytest.param(
            {"app/registry.py": "RULES = ['app.service.Report']\nprint(RULES)"},
            id="dotted-reference",
        ),
        pytest.param(
            {
                "pyproject.toml": "[project]\nname = 'app'\n[project.scripts]\nreport = 'app.service:Report'\n"
            },
            id="console-script",
        ),
        pytest.param(
            {
                "pyproject.toml": "[project]\nname = 'app'\n[project.entry-points.plugins]\nreport = 'app.service:Report'\n"
            },
            id="plugin-entry-point",
        ),
    ],
)
def test_uses_outside_the_module_preserve_a_definition(
    tmp_path: Path, files: dict[str, str]
) -> None:
    root = _unused_project(
        tmp_path,
        "class Report: pass\ndef start(): pass\n",
        files,
    )
    assert _unused(root) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "class Report: pass\ndef build() -> 'Report': ...\nbuild()",
            id="forward-reference",
        ),
        pytest.param(
            "class Report: pass\nHANDLERS = {'report': Report}\nprint(HANDLERS)",
            id="registry",
        ),
        pytest.param("__all__ = ['Report']\nclass Report: pass", id="explicit-export"),
        pytest.param(
            "class Report: pass\nprint(globals()['Report'])", id="globals-lookup"
        ),
        pytest.param("@register\nclass Report: pass", id="class-decorator"),
        pytest.param("@register\ndef report(): pass", id="function-decorator"),
        pytest.param(
            "import pydantic\nclass Report(pydantic.BaseModel): pass",
            id="pydantic-model",
        ),
        pytest.param("class Report(metaclass=Registry): pass", id="metaclass"),
        pytest.param(
            "class Plugin:\n    def __init_subclass__(cls): REGISTRY.append(cls)\nclass Report(Plugin): pass\nREGISTRY = []\nprint(REGISTRY)",
            id="subclass-hook",
        ),
        pytest.param(
            "class Report:\n    def render(self, kind): return getattr(self, 'render_' + kind)()\n    def render_text(self): return 1\nReport().render('text')",
            id="dynamic-dispatch",
        ),
        pytest.param(
            "class Report:\n    def __str__(self): return 'report'\nReport()",
            id="special-method",
        ),
    ],
)
def test_registration_reflection_and_exports_preserve_a_definition(
    tmp_path: Path, source: str
) -> None:
    assert _unused(_unused_project(tmp_path, source)) == []


@pytest.mark.parametrize(
    "reflection",
    [
        "class Proxy:\n    def __getattr__(self, name): return name\nprint(Proxy)",
        "class Record:\n    def fields(self): return vars(self)\nRecord().fields()",
        "def scope():\n    return locals()\nscope()",
    ],
)
def test_reflection_inside_a_class_or_function_keeps_module_definitions_checked(
    tmp_path: Path, reflection: str
) -> None:
    source = f"def start(): pass\ndef orphan(): pass\n{reflection}\n"
    assert _unused(_unused_project(tmp_path, source)) == ["function orphan"]


def test_public_package_initializer_names_count_as_package_interface(
    tmp_path: Path,
) -> None:
    root = _unused_project(
        tmp_path,
        "def start(): pass\n",
        {
            "app/__init__.py": "def public(): pass\nclass Public: pass\ndef _hidden(): pass\n"
        },
    )
    assert _unused(root) == ["function _hidden"]


def test_prefer_private_symbol_leaves_unused_symbols_to_this_rule(
    tmp_path: Path,
) -> None:
    root = _unused_project(
        tmp_path,
        "LIMIT = 3\ndef helper(): return LIMIT\ndef legacy(): pass\ndef start(): return helper()\n",
    )
    write_project(
        root,
        {
            "smelt.yml": UNUSED_DEFINITION_CONFIG.replace(
                "on}", "on, visibility/prefer-private-symbol: on}"
            )
        },
    )
    assert [
        (
            item.code,
            (item.expected or {}).get("member") or (item.expected or {}).get("name"),
        )
        for item in violations(root)
    ] == [
        ("visibility/prefer-private-symbol", "LIMIT"),
        ("visibility/prefer-private-symbol", "helper"),
        ("complexity/unused-definition", "legacy"),
    ]


def test_unused_definition_is_opt_in_selectable_and_suppressible(
    tmp_path: Path,
) -> None:
    root = _unused_project(tmp_path, "def legacy(): pass\ndef start(): pass\n")
    write_project(root, {"smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"})
    assert _unused(root) == []
    assert _unused(root, CheckOptions(select=("complexity/unused-definition",))) == [
        "function legacy"
    ]
    write_project(
        root,
        {
            "smelt.yml": UNUSED_DEFINITION_CONFIG,
            "app/service.py": "def legacy(): pass  # smelt: ignore[complexity/unused-definition] -- loaded by the plugin host\ndef start(): pass\n",
        },
    )
    outcome = check(root)
    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1


_TESTING = (
    "def light(name): return name\n"
    "def numeric(name): return name\n"
    "def helper(name): return name\n"
    "class Builder:\n"
    "    def build(self): return 1\n"
    "LIMIT = 3\n"
    "print(LIMIT)\n"
)


def _declared_project(tmp_path: Path, names: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\n"
                "project: {root_packages: [app]}\n"
                "rules: {visibility/prefer-private-symbol: on}\n"
                "architecture:\n"
                "  packages:\n"
                "    app:\n"
                "      match: app\n"
                "      public_symbols:\n"
                f"      - names: [{names}]\n"
                "        reason: Other repositories build exposes with these helpers.\n"
            ),
            "app/__init__.py": "",
            "app/testing.py": _TESTING,
            "tests/test_testing.py": (
                "from app.testing import Builder, light, numeric, helper\n"
                "def test_light(): assert light('a') == numeric('a') == helper('a')\n"
                "def test_build(): assert Builder().build() == 1\n"
            ),
        },
    )


def test_declared_public_symbols_are_kept_and_the_rest_of_the_module_is_checked(
    tmp_path: Path,
) -> None:
    root = _declared_project(
        tmp_path, "testing.light, testing.numeric, testing.Builder.build"
    )

    report = check(root).report

    assert sorted(v.target_module or v.message for v in report.violations) == [
        "app.testing.LIMIT",
        "app.testing.helper is public; unused outside tests among analyzed modules",
    ]
    assert report.configuration_diagnostics == ()


def test_declared_public_symbols_count_as_use_for_unused_definition(
    tmp_path: Path,
) -> None:
    root = _unused_project(
        tmp_path,
        "def start(): pass\n"
        "def light(name): return name\n"
        "def orphan(): pass\n"
        "class Builder:\n"
        "    def build(self): return 1\n",
        {
            "smelt.yml": UNUSED_DEFINITION_CONFIG + "architecture:\n"
            "  packages:\n"
            "    app:\n"
            "      match: app\n"
            "      public_symbols:\n"
            "      - names: [service.light, service.Builder]\n"
            "        reason: Other repositories build devices with these helpers.\n"
        },
    )

    assert _unused(root) == ["function orphan"]


def test_names_that_no_module_defines_are_reported_after_a_complete_check(
    tmp_path: Path,
) -> None:
    root = _declared_project(
        tmp_path, "testing.light, testing.ligth, testing, missing.thing"
    )

    report = check(root).report
    key = "architecture.packages.app.public_symbols[0].names"
    assert [(d.key, d.message) for d in report.configuration_diagnostics] == [
        (f"{key}[1]", "app.testing.ligth matches no name that app.testing defines"),
        (f"{key}[2]", "app.testing names a module, not a symbol"),
        (f"{key}[3]", "app.missing.thing matches no name that app defines"),
    ]
    assert (
        check(
            root, CheckOptions(paths=("app/testing.py",))
        ).report.configuration_diagnostics
        == ()
    )


def test_context_shows_why_a_symbol_is_public(tmp_path: Path) -> None:
    root = _declared_project(tmp_path, "testing.light")

    result = check(root)
    target = resolve_target(result.context, "app/testing.py")
    brief = build_briefing(result.context, target, result.report)

    [contract] = brief.to_json()["contracts"]
    assert contract["public_symbols"] == [
        {
            "names": ["app.testing.light"],
            "reason": "Other repositories build exposes with these helpers.",
        }
    ]
    assert (
        "  Public by design: app.testing.light; reason: Other repositories build exposes with these helpers."
        in render_briefing(brief, result.context)
    )


_PUBLIC_API_SOURCE = (
    "def light(name): return name\n"
    "def numeric(name): return name\n"
    "def helper(name): return name\n"
    "class Builder:\n"
    "    def build(self): return 1\n"
    "    def run(self): return self.build()\n"
    "LIMIT = 3\n"
    "print(LIMIT)\n"
)


def _public_api_project(tmp_path: Path, entries: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 6\n"
                "project:\n"
                "  root_packages: [app]\n"
                f"  public_api: {{{entries}}}\n"
                "rules: {visibility/prefer-private-symbol: on}\n"
            ),
            "app/__init__.py": "",
            "app/testing.py": _PUBLIC_API_SOURCE,
            "tests/test_testing.py": (
                "from app.testing import Builder, light, numeric, helper\n"
                "def test_light(): assert light('a') == numeric('a') == helper('a')\n"
                "def test_run(): assert Builder().run() == 1\n"
            ),
        },
    )


def _reported(root: Path) -> list[str]:
    return sorted(
        item.target_module or item.message.split(" ", 1)[0]
        for item in check(root).report.violations
    )


def test_public_api_module_keeps_every_public_name_it_defines(
    tmp_path: Path,
) -> None:
    root = _public_api_project(
        tmp_path, "app.testing: Other repositories test with it."
    )

    report = check(root).report

    assert report.violations == ()
    assert report.configuration_diagnostics == ()


def test_public_api_name_keeps_that_name_and_the_members_of_a_class(
    tmp_path: Path,
) -> None:
    root = _public_api_project(
        tmp_path,
        "app.testing.light: Other repositories test with it., "
        "app.testing.Builder: Other repositories build devices with it.",
    )

    assert _reported(root) == [
        "app.testing.LIMIT",
        "app.testing.helper",
        "app.testing.numeric",
    ]


def test_public_api_package_does_not_keep_the_names_of_its_submodules(
    tmp_path: Path,
) -> None:
    root = _public_api_project(tmp_path, "app: Other repositories import it.")

    assert _reported(root) == [
        "app.testing.Builder.build",
        "app.testing.LIMIT",
        "app.testing.helper",
        "app.testing.light",
        "app.testing.numeric",
    ]


def test_public_api_module_counts_as_use_but_private_names_stay_checked(
    tmp_path: Path,
) -> None:
    root = _unused_project(
        tmp_path,
        "def start(): pass\n"
        "def light(name): return name\n"
        "def _orphan(): pass\n"
        "class Builder:\n"
        "    def build(self): return 1\n"
        "    def _reset(self): return 0\n"
        "class _Draft:\n"
        "    def build(self): return 1\n",
        {
            "smelt.yml": (
                "version: 6\n"
                "project:\n"
                "  root_packages: [app]\n"
                "  public_api: {app.service: Other repositories build devices with it.}\n"
                "rules: {complexity/unused-definition: on}\n"
            )
        },
    )

    assert sorted(_unused(root)) == [
        "class _Draft",
        "function _orphan",
        "method Builder._reset",
    ]


def test_public_api_entry_that_nothing_defines_is_reported_after_a_complete_check(
    tmp_path: Path,
) -> None:
    root = _public_api_project(
        tmp_path,
        "app.testing: a, app.testing.ligth: b, app.fakes: c, other.testing: d",
    )

    report = check(root).report

    assert [(d.key, d.message) for d in report.configuration_diagnostics] == [
        (
            "project.public_api.app.testing.ligth",
            "app.testing.ligth matches no module and no name that app.testing defines",
        ),
        (
            "project.public_api.app.fakes",
            "app.fakes matches no module and no name that app defines",
        ),
        (
            "project.public_api.other.testing",
            "other.testing matches no analyzed module",
        ),
    ]
    assert (
        check(
            root, CheckOptions(paths=("app/testing.py",))
        ).report.configuration_diagnostics
        == ()
    )


def test_findings_name_public_api_as_the_way_to_keep_an_outside_callers_name(
    tmp_path: Path,
) -> None:
    root = _public_api_project(tmp_path, "app.testing.Builder: Other repositories.")
    write_project(
        root,
        {
            "smelt.yml": (
                "version: 6\n"
                "project: {root_packages: [app]}\n"
                "rules:\n"
                "  visibility/prefer-private-symbol: on\n"
                "  complexity/unused-definition: on\n"
            ),
            "app/testing.py": _PUBLIC_API_SOURCE + "def orphan(): pass\n",
        },
    )

    hints = {item.code: item.hint or "" for item in check(root).report.violations}

    assert all("project.public_api" in hint for hint in hints.values())
    assert sorted(hints) == [
        "complexity/unused-definition",
        "visibility/prefer-private-symbol",
    ]
