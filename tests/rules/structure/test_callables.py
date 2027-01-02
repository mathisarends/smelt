from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

_RULE = "idioms/prefer-callable"
_SELECT = CheckOptions(select=(_RULE,))
_CONFIG = "version: 6\nproject: {root_packages: [app]}\n"


def _project(root: Path, source: str) -> Path:
    return write_project(
        root,
        {"smelt.yml": _CONFIG, "app/__init__.py": "", "app/reports.py": source},
    )


@pytest.mark.parametrize(
    ("owner", "method", "reason"),
    [
        ("ValidateReport", "execute", "generic verb"),
        ("ImportOrders", "run", "generic verb"),
        ("SendInvoice", "handle", "generic verb"),
        ("ReportValidator", "validate_report", "repeats"),
        ("ReportPresenter", "present", "repeats"),
        ("ToolResultFormatter", "format", "repeats"),
        ("HTTPReportParser", "parse_http_report", "repeats"),
        ("OrderSender", "send", "repeats"),
        ("ValidateReport", "validate_report", "repeats"),
    ],
)
@pytest.mark.parametrize("prefix", ["", "async "], ids=["sync", "async"])
def test_one_operation_has_a_specific_reason(
    tmp_path: Path, owner: str, method: str, reason: str, prefix: str
) -> None:
    root = _project(
        tmp_path,
        f"""
        class {owner}:
            def __init__(self, client):
                self._client = client

            {prefix}def {method}(self, /, value):
                return self._submit(value)

            def _submit(self, value):
                return self._client(value)

        arbitrary_name = {owner}(client)
        """,
    )
    assert violations(root) == []
    [item] = violations(root, _SELECT)
    assert item.code == _RULE
    assert item.line == 5
    assert f"{owner}.{method}" in item.message
    assert reason in item.message
    assert item.hint
    assert "__call__" in item.hint
    assert item.fix is None


@pytest.mark.parametrize(
    ("owner", "method"),
    [
        ("ReportValidator", "validate_permissions"),
        ("ReportFormatter", "format_as_markdown"),
        ("ToolResultFormatter", "format_result"),
        ("ReportService", "validate"),
        ("ReportService", "execute"),
        ("PriceTable", "get"),
        ("Restocker", "run"),
        ("ValidationReport", "execute"),
        ("ReportPresenters", "present"),
        ("SendInvoice", "send_receipt"),
        ("ReportValidator", "valid"),
    ],
)
def test_preserves_named_actions(tmp_path: Path, owner: str, method: str) -> None:
    root = _project(tmp_path, f"class {owner}:\n    def {method}(self): return 1")
    assert violations(root, _SELECT) == []


@pytest.mark.parametrize(
    "source",
    [
        "class ValidateReport(Protocol):\n    def execute(self): ...",
        "class ValidateReport(Base):\n    def execute(self): return 1",
        "class ValidateReport(metaclass=Meta):\n    def execute(self): return 1",
        "@register\nclass ValidateReport:\n    def execute(self): return 1",
        "class ValidateReport:\n    @override\n    def execute(self): return 1",
        "class ValidateReport:\n    @staticmethod\n    def execute(value): return value",
        "class ValidateReport:\n    @classmethod\n    def execute(cls): return 1",
        "class ValidateReport:\n    @property\n    def execute(self): return 1",
        "class ValidateReport:\n    def execute(self): return 1\n    def reset(self): pass",
        "class ValidateReport:\n    def execute(self): return 1\n    def __call__(self): pass",
        "class ValidateReport:\n    def execute(self): return 1\n    __call__ = execute",
        "class Restocker:\n    async def run(self):\n        while True: await tick()",
        "class ImportOrders:\n    async def run(self):\n        try:\n            while True: await tick()\n        finally: close()",
        "class OrderSender:\n    def send(self):\n        while True: tick()",
    ],
)
def test_preserves_contracts_and_lifecycles(tmp_path: Path, source: str) -> None:
    assert violations(_project(tmp_path, source), _SELECT) == []


def test_project_contracts_require_more_than_a_shared_method_name(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """
        class ReportPresenter:
            def present(self, verdict: str) -> str: return verdict

        class ErrorPresenter:
            def present(self, verdict: int) -> str: return str(verdict)

        class SendInvoice:
            def handle(self, invoice): return publish(invoice)
        """,
    )
    write_project(
        root,
        {
            "smelt.yml": _CONFIG + f"rules: {{{_RULE}: on}}\n",
            "app/contracts.py": """
                from typing import Protocol as Port
                from app.reports import SendInvoice

                class Presenter(Port):
                    def present(self, verdict: str) -> str: ...

                class SendReminder(SendInvoice):
                    def handle(self, invoice): return super().handle(invoice)
                """,
        },
    )
    [item] = violations(root)
    assert "ErrorPresenter.present" in item.message


def test_loop_in_another_scope_does_not_hide_the_operation(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        class ImportOrders:
            def run(self):
                def ids():
                    while True: yield next_id()
                return import_batch(ids())
        """,
    )
    [item] = violations(root, _SELECT)
    assert "ImportOrders.run" in item.message
