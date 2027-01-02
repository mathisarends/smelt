from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

ONLY_TST001 = CheckOptions(select=("tests/misplaced-test",))

MIRROR_SOURCES = {
    "app/__init__.py": "",
    "app/billing/__init__.py": "",
    "app/billing/invoice.py": "",
    "app/billing/payment.py": "",
    "app/billing/stripe/__init__.py": "",
}


def _mirror(tmp_path: Path, tests: dict[str, str], options: str = "") -> Path:
    config = (
        "version: 5\nproject:\n  root_packages: [app]\n"
        f"tests:\n  layout: mirror\n{options}"
    )
    return write_project(tmp_path, {"smelt.yml": config, **MIRROR_SOURCES, **tests})


class TestMirrorLayout:
    @pytest.mark.parametrize(
        "test_roots",
        [
            pytest.param(["tests", "tests/unit"], id="parent-first"),
            pytest.param(["tests/unit", "tests"], id="child-first"),
        ],
    )
    def test_overlapping_roots_use_the_most_specific_root(
        self, tmp_path: Path, test_roots: list[str]
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": (
                    "version: 5\nproject:\n  root_packages: [app]\n"
                    f"  test_roots: {json.dumps(test_roots)}\n"
                    "tests: {layout: mirror}\n"
                ),
                **MIRROR_SOURCES,
                "tests/unit/billing/test_invoice.py": "",
                "tests/billing/test_payment.py": "",
            },
        )

        assert violations(root, ONLY_TST001) == []

    def test_test_support_has_no_mirrored_place(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/fakes.py": "",
                "tests/elsewhere/builders.py": "",
                "tests/billing/test_invoice.py": "",
            },
        )

        assert violations(root, ONLY_TST001) == []

    @pytest.mark.parametrize("prefix", ["", "./"])
    @pytest.mark.parametrize("separator", ["/", "\\"])
    def test_workspace_roots_have_canonical_paths(
        self,
        tmp_path: Path,
        prefix: str,
        separator: str,
    ) -> None:
        sources = [
            prefix + p.replace("/", separator)
            for p in ("backend/src", "libs/agent/src")
        ]
        tests = [
            prefix + p.replace("/", separator) + separator
            for p in ("backend/tests", "libs/agent/tests")
        ]
        root = write_project(
            tmp_path,
            {
                "smelt.yml": (
                    "version: 5\nproject:\n  root_packages: [app, agent]\n"
                    f"  source_roots: {json.dumps(sources)}\n  test_roots: {json.dumps(tests)}\n"
                    "tests: {layout: mirror}\n"
                ),
                "backend/src/app/__init__.py": "",
                "backend/src/app/invoice.py": "",
                "backend/tests/test_invoice.py": "",
                "libs/agent/src/agent/__init__.py": "",
                "libs/agent/src/agent/tool.py": "",
                "libs/agent/tests/test_tool.py": "",
            },
        )

        assert violations(root, ONLY_TST001) == []

    def test_mirrored_paths_pass_whatever_they_import(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/billing/test_invoice.py": "import os\n",
                "tests/billing/test_billing.py": "",
                "tests/billing/stripe/test_stripe.py": "",
                "tests/test_app.py": "",
                "tests/billing/conftest.py": "",
                "tests/billing/helpers.py": "",
            },
        )

        assert violations(root, ONLY_TST001) == []

    def test_imports_name_the_mirrored_location(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {"tests/test_invoice.py": "from app.billing.invoice import total\n"},
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == "test_invoice.py belongs in tests/billing/"
        assert found.expected == {
            "path": "tests/billing/test_invoice.py",
            "source": "app/billing/invoice.py",
            "subject": "module",
            "evidence": "imports",
        }

    def test_orphaned_test_is_reported(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/billing/test_ghost.py": "",
                "tests/billing/test_payments.py": "from app.billing import payment\n",
            },
        )

        found = violations(root, ONLY_TST001)

        assert [(v.path, v.message) for v in found] == [
            (
                "tests/billing/test_ghost.py",
                "test_ghost.py has no source module at its mirrored path "
                "app/billing/ghost.py",
            ),
            (
                "tests/billing/test_payments.py",
                "test_payments.py has no source module at its mirrored path "
                "app/billing/payments.py "
                '(did you mean "payment.py"?)',
            ),
        ]
        assert found[0].expected == {"source": "app/billing/ghost.py"}
        assert found[1].expected is not None
        assert found[1].expected["subject"] == "unknown"
        assert [c["module"] for c in found[1].expected["candidates"]] == [
            "app.billing.payment"
        ]

    def test_package_test_must_live_in_the_package_dir(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/test_billing.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.path == "tests/test_billing.py"

    def test_package_is_not_a_module(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/billing/test_stripe.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.path == "tests/billing/test_stripe.py"
        assert found.message == "test_stripe.py belongs in tests/billing/stripe/"
        assert found.expected == {
            "path": "tests/billing/stripe/test_stripe.py",
            "source": "app/billing/stripe/",
            "subject": "package",
            "evidence": "name",
        }

    def test_suffixes_are_off_by_default(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/billing/test_invoice_rounding.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.path == "tests/billing/test_invoice_rounding.py"

    def test_suffixes_when_enabled(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/billing/test_invoice_rounding.py": "",
                "tests/billing/test_invoice_tax_rules.py": "",
                "tests/billing/test_ghost_rounding.py": "",
            },
            "  mirror_suffixes: true\n",
        )

        [found] = violations(root, ONLY_TST001)

        assert found.path == "tests/billing/test_ghost_rounding.py"

    def test_ignored_paths_are_skipped(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/integration/test_checkout.py": "",
                "tests/e2e/flows/test_signup.py": "",
            },
            "ignore:\n  - rule: tests/misplaced-test\n"
            '    paths: ["tests/integration/**", "tests/e2e"]\n'
            "    reason: These tests span the application.\n",
        )

        assert violations(root, ONLY_TST001) == []

    def test_unmirrored_tests_need_no_source_module(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/integration/test_checkout.py": "",
                "tests/integration/flows/test_signup.py": "",
                "tests/test_ghost.py": "",
            },
            "  unmirrored: [tests/integration/**]\n",
        )

        report = check(root, ONLY_TST001).report

        assert [v.path for v in report.violations] == ["tests/test_ghost.py"]
        assert report.configuration_diagnostics == ()

    def test_other_rules_still_check_unmirrored_tests(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {"tests/integration/test_checkout.py": "def test_checkout(): pass\n"},
            "  unmirrored: [tests/integration/**]\n"
            "rules: {tests/missing-outcome-check: on}\n",
        )

        [found] = violations(root)

        assert found.code == "tests/missing-outcome-check"

    def test_unmirrored_glob_without_a_test_file_is_reported(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/integration/test_checkout.py": "",
                "tests/e2e/conftest.py": "",
                "tests/e2e/browser.py": "",
            },
            "  unmirrored: [tests/integration/**, tests/e2e/**]\n",
        )

        report = check(root).report

        assert [(d.key, d.message) for d in report.configuration_diagnostics] == [
            (
                "tests.unmirrored[1]",
                '"tests/e2e/**" matches no test file. Correct the glob or remove it.',
            )
        ]
        partial = check(root, CheckOptions(paths=("tests/integration",))).report
        assert partial.configuration_diagnostics == ()

    def test_finding_names_the_place_for_tests_without_a_module(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(tmp_path, {"tests/test_checkout.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.hint is not None
        assert "in a directory that tests.unmirrored lists" in found.hint

    @pytest.mark.parametrize(
        ("path", "options"),
        [
            pytest.param("tests/test___init__.py", "", id="root-package"),
            pytest.param("tests/billing/test___init__.py", "", id="subpackage"),
            pytest.param(
                "tests/billing/test___init___exports.py",
                "  mirror_suffixes: true\n",
                id="topic",
            ),
            pytest.param(
                "tests/app/billing/test___init__.py",
                '  mirror: "{root}/{path}/test_{module}.py"\n',
                id="root-pattern",
            ),
        ],
    )
    def test_init_test_covers_the_package_initializer(
        self, tmp_path: Path, path: str, options: str
    ) -> None:
        root = _mirror(tmp_path, {path: "import app\n"}, options)

        assert violations(root, ONLY_TST001) == []

    def test_init_test_needs_an_initializer(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/ghost/test___init__.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.expected == {"source": "app/ghost/__init__.py"}

    @pytest.mark.parametrize(
        ("options", "ending"),
        [
            pytest.param(
                "  mirror_suffixes: true\n",
                "name it test_billing_refunds.py.",
                id="suffixes",
            ),
            pytest.param(
                "",
                "name it test_billing_refunds.py with tests.mirror_suffixes: true.",
                id="no-suffixes",
            ),
        ],
    )
    def test_a_test_through_the_facade_can_name_its_package(
        self, tmp_path: Path, options: str, ending: str
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/billing/__init__.py": "from .invoice import Invoice as Invoice\n",
                "app/billing/invoice.py": "class Invoice: ...\n",
                "tests/billing/test_refunds.py": "from app.billing import Invoice\n",
            },
            options,
        )

        [found] = violations(root, ONLY_TST001)

        assert found.hint is not None
        assert found.hint.endswith(f" If it tests app.billing as a whole, {ending}")

    def test_a_test_of_another_package_gets_no_package_name(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/orders.py": "class Order: ...\n",
                "tests/billing/test_refunds.py": "from app.orders import Order\n",
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert "as a whole" not in (found.hint or "")

    def test_name_outside_the_pattern(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/billing/invoice_test.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "invoice_test.py does not match tests.mirror ({path}/test_{module}.py)"
        )

    def test_name_outside_the_pattern_with_imports(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {"tests/billing/invoice_test.py": "from app.billing import invoice\n"},
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == "invoice_test.py should be named test_invoice.py"
        assert found.expected == {
            "path": "tests/billing/test_invoice.py",
            "source": "app/billing/invoice.py",
            "subject": "module",
            "evidence": "imports",
        }


class TestMirrorPattern:
    def test_suffix_style(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {"tests/billing/invoice_test.py": "", "tests/billing/billing_test.py": ""},
            '  mirror: "{path}/{module}_test.py"\n',
        )

        assert violations(root, ONLY_TST001) == []

    def test_with_root_package(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/app/billing/test_invoice.py": "",
                "tests/other/billing/test_invoice.py": "",
            },
            '  mirror: "{root}/{path}/test_{module}.py"\n',
        )

        [found] = violations(root, ONLY_TST001)

        assert found.path == "tests/other/billing/test_invoice.py"

    def test_prefix_directory(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/unit/billing/test_invoice.py": "",
                "tests/billing/test_payment.py": "from app.billing import payment\n",
            },
            '  mirror: "unit/{path}/test_{module}.py"\n',
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == "test_payment.py belongs in tests/unit/billing/"
        assert found.expected == {
            "path": "tests/unit/billing/test_payment.py",
            "source": "app/billing/payment.py",
            "subject": "module",
            "evidence": "imports",
        }


WORKSPACE_CONFIG = """
    version: 5
    project:
      root_packages: [backend, agent]
      source_roots: [backend/src, libs/agent/src]
      test_roots: [backend/tests, libs/agent/tests]
    tests:
      layout: mirror
"""
WORKSPACE_SOURCES = {
    "backend/src/backend/__init__.py": "",
    "backend/src/backend/users/__init__.py": "",
    "backend/src/backend/users/repository.py": "",
    "libs/agent/src/agent/__init__.py": "",
    "libs/agent/src/agent/tools/__init__.py": "",
    "libs/agent/src/agent/tools/executor.py": "",
}


class TestWorkspace:
    def test_each_test_root_mirrors_its_own_member(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": WORKSPACE_CONFIG,
                **WORKSPACE_SOURCES,
                "backend/tests/users/test_repository.py": "",
                "libs/agent/tests/tools/test_executor.py": "",
            },
        )

        assert violations(root, ONLY_TST001) == []

    def test_orphan_names_the_source_of_its_member(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": WORKSPACE_CONFIG,
                **WORKSPACE_SOURCES,
                "libs/agent/tests/tools/test_ghost.py": "",
                "backend/tests/tools/test_executor.py": "",
            },
        )

        found = violations(root, ONLY_TST001)

        assert [v.message for v in found] == [
            "test_executor.py has no source module at its mirrored path "
            "backend/src/backend/tools/executor.py",
            "test_ghost.py has no source module at its mirrored path "
            "libs/agent/src/agent/tools/ghost.py",
        ]


class TestSuggestions:
    def test_name_spelling_out_the_package_is_renamed(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/billing/test_billing_invoice.py": (
                    "from app.billing import payment\n"
                    "from app.billing.invoice import Invoice\n"
                )
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_billing_invoice.py should be named test_invoice.py"
        )
        assert found.source_module is None
        assert found.expected == {
            "path": "tests/billing/test_invoice.py",
            "source": "app/billing/invoice.py",
            "subject": "module",
            "evidence": "imports",
        }

    def test_name_ending_in_a_neighbouring_module_is_renamed(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(tmp_path, {"tests/billing/test_billing_payment.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_billing_payment.py should be named test_payment.py"
        )

    def test_name_suffix_loses_against_imports_of_another_module(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/billing/stripe/charges.py": "",
                "tests/billing/test_billing_stripe_payment.py": (
                    "from app.billing.stripe.charges import charge\n"
                ),
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message.startswith(
            "test_billing_stripe_payment.py has no source module"
        )

    def test_never_suggests_a_path_another_test_holds(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/billing/test_payment.py": "",
                "tests/billing/test_billing_payment.py": "",
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.path == "tests/billing/test_billing_payment.py"
        assert found.message.startswith("test_billing_payment.py has no source module")
        assert found.hint is not None
        assert found.hint.endswith(
            "tests/billing/test_payment.py already exists; merge the two tests."
        )

    def test_typo_suggests_the_imported_neighbouring_module(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {"tests/billing/test_invoise.py": "from app.billing import invoice\n"},
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message.endswith('(did you mean "invoice.py"?)')

    def test_similar_name_alone_names_no_subject(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/billing/test_invoise.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_invoise.py has no source module at its mirrored path "
            "app/billing/invoise.py"
        )
        assert found.expected == {"source": "app/billing/invoise.py"}

    def test_typo_is_only_suggested_for_an_imported_module(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "tests/billing/test_invoise.py": "from app.billing import payment\n",
                "tests/billing/test_paymnt.py": "from app.billing import payment\n",
            },
        )

        found = violations(root, ONLY_TST001)

        assert [v.message for v in found] == [
            "test_invoise.py has no source module at its mirrored path "
            "app/billing/invoise.py",
            "test_paymnt.py has no source module at its mirrored path "
            'app/billing/paymnt.py (did you mean "payment.py"?)',
        ]

    def test_shared_file_extension_does_not_make_names_similar(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {"app/billing/errors.py": "", "tests/billing/test_memory.py": ""},
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_memory.py has no source module at its mirrored path "
            "app/billing/memory.py"
        )
        assert found.hint is not None
        assert found.hint.startswith(
            "A path without a source module does not mean the tested behaviour is "
            "missing."
        )

    def test_package_wins_over_a_similarly_named_module(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/billing/channels.py": "",
                "app/billing/commands/__init__.py": "",
                "app/billing/commands/refund.py": "",
                "tests/billing/test_commands.py": (
                    "from app.billing.commands.refund import Refund\n"
                ),
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == "test_commands.py belongs in tests/billing/commands/"
        assert found.expected == {
            "path": "tests/billing/commands/test_commands.py",
            "source": "app/billing/commands/",
            "subject": "package",
            "evidence": "imports",
        }

    def test_package_name_loses_against_imports_from_elsewhere(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {"tests/billing/test_stripe.py": "from app.billing import invoice\n"},
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_stripe.py has no source module at its mirrored path "
            "app/billing/stripe.py"
        )

    def test_facade_imports_name_the_package_the_test_covers(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/billing/__init__.py": (
                    "from .commands import Refund\nfrom .models import Command\n"
                ),
                "app/billing/models.py": "class Command: ...\n",
                "app/billing/commands/__init__.py": "from .refund import Refund\n",
                "app/billing/commands/refund.py": "class Refund: ...\n",
                "tests/billing/test_commands.py": (
                    "from app.billing import Command, Refund\n"
                ),
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == "test_commands.py belongs in tests/billing/commands/"
        assert found.expected is not None
        assert found.expected["evidence"] == "imports"

    def test_two_imported_subjects_of_one_name_stay_undecided(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/auth/__init__.py": "",
                "app/auth/application/__init__.py": (
                    "from .bootstrap import AdminBootstrap\n"
                ),
                "app/auth/application/bootstrap.py": "class AdminBootstrap: ...\n",
                "app/auth/infrastructure/__init__.py": "",
                "app/auth/infrastructure/bootstrap.py": "def seed() -> None: ...\n",
                "tests/auth/test_bootstrap.py": (
                    "from app.auth.application import AdminBootstrap\n"
                    "from app.auth.infrastructure.bootstrap import seed\n"
                ),
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_bootstrap.py has no source module at its mirrored path "
            "app/auth/bootstrap.py; it imports 2 modules named bootstrap"
        )
        assert found.expected is not None
        assert "path" not in found.expected
        assert found.expected["subject"] == "ambiguous"
        assert found.expected["candidates"] == [
            {
                "module": "app.auth.application.bootstrap",
                "kind": "module",
                "source": "app/auth/application/bootstrap.py",
                "test_path": "tests/auth/application/test_bootstrap.py",
                "imports": ["AdminBootstrap"],
                "via": ["app.auth.application"],
            },
            {
                "module": "app.auth.infrastructure.bootstrap",
                "kind": "module",
                "source": "app/auth/infrastructure/bootstrap.py",
                "test_path": "tests/auth/infrastructure/test_bootstrap.py",
                "imports": ["seed"],
                "via": [],
            },
        ]
        assert found.hint is not None
        assert found.hint.startswith(
            "It imports auth/application/bootstrap.py, auth/infrastructure/bootstrap.py."
        )

    def test_topic_prefix_is_not_a_package_path(self, tmp_path: Path) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/billing/events.py": "",
                "tests/billing/test_workspace_update_events.py": (
                    "from app.billing.events import Updated\n"
                ),
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert found.message == (
            "test_workspace_update_events.py has no source module at its mirrored "
            "path app/billing/workspace_update_events.py"
        )

    def test_other_imported_module_with_a_similar_name_is_no_typo(
        self, tmp_path: Path
    ) -> None:
        root = _mirror(
            tmp_path,
            {
                "app/billing/spotify_search.py": "",
                "tests/billing/test_spotify_service.py": (
                    "from app.billing import spotify_search\n"
                ),
            },
        )

        [found] = violations(root, ONLY_TST001)

        assert "did you mean" not in found.message
        assert found.expected is not None
        assert found.expected["candidates"][0]["module"] == "app.billing.spotify_search"

    def test_name_only_move_says_so(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/billing/test_stripe.py": "import os\n"})

        [found] = violations(root, ONLY_TST001)

        assert found.expected is not None
        assert found.expected["evidence"] == "name"
        assert found.hint is not None
        assert "Only its name points there" in found.hint

    def test_missing_root_placeholder_is_pointed_out(self, tmp_path: Path) -> None:
        root = _mirror(tmp_path, {"tests/app/billing/test_invoice.py": ""})

        [found] = violations(root, ONLY_TST001)

        assert found.hint is not None
        assert found.hint.endswith(
            'The test path starts with the root package "app"; if all tests do, '
            'set tests.mirror to "{root}/{path}/test_{module}.py".'
        )
