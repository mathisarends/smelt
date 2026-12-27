from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from typing import TYPE_CHECKING

import pytest

from smelt.analysis.errors import AnalysisError
from smelt.config import ConfigError
from smelt.diagnostics.debt import Debt, DebtEntry, fingerprint
from smelt.engine.check import CheckOptions
from tests.helpers import (
    FIXTURES,
    LAYERED_CONFIG,
    LAYERED_POLICY,
    check,
    codes_at,
    coverage_of,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path

GATEWAY_EXPECTED = [
    (
        "architecture/import-cycle",
        "src/gateway/features/billing/application/invoices.py",
        1,
    ),
    (
        "architecture/composition-root-leak",
        "src/gateway/features/voice/api/routes.py",
        3,
    ),
    (
        "architecture/cross-feature-import",
        "src/gateway/features/voice/api/routes.py",
        4,
    ),
    (
        "architecture/forbidden-layer-dependency",
        "src/gateway/features/voice/application/session.py",
        1,
    ),
    (
        "architecture/forbidden-layer-dependency",
        "src/gateway/features/voice/application/session.py",
        5,
    ),
    (
        "architecture/forbidden-layer-dependency",
        "src/gateway/features/voice/domain/session.py",
        4,
    ),
    ("architecture/shared-imports-feature", "src/gateway/shared/clock.py", 1),
]


FORBIDDEN = "api/forbidden-module-import"
PRIVATE = "tests/private-access"
POSITIONAL = "complexity/excess-positional-parameters"
FACADE_IMPORT = "api/prefer-facade-import"
IMPORT_STYLE = "layout/import-style-convention"
MISSING_POLICY = "meta/missing-rule-policy"
UNCOVERED_FACADE = "meta/uncovered-package-facade"
UNUSED = "meta/unused-suppression"
DUPLICATE_ENUM = "modeling/duplicate-str-enum"
FILE_NAME = "layout/file-name-convention"


def _contracted(tmp_path: Path, conftest: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"
                "architecture:\n  packages:\n    feat: {match: app.feat, public: ['.']}\n"
                f"rules: {{{FORBIDDEN}: on, {PRIVATE}: on}}\n"
            ),
            "app/__init__.py": "",
            "app/feat/__init__.py": "",
            "app/feat/_x.py": "a = 1\nb = 2\n",
            "app/feat/_y.py": "",
            "tests/conftest.py": conftest,
        },
    )


def _positional(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                f"rules: {{{POSITIONAL}: on}}\n"
            ),
            "app/__init__.py": "",
            "app/api.py": source,
        },
    )


_TWO_IMPORTS = "from app.infra import db\nimport app.infra.db\n"
_IGNORE_SERVICE = (
    "ignore:\n  - rule: architecture/forbidden-layer-dependency\n"
    "    paths: [app/application/service.py]\n    reason: legacy\n"
)
_UNUSED_AUDITED = LAYERED_CONFIG.replace(
    "rules: {", "rules: {meta/unused-suppression: on, ", 1
)


def _layered(tmp_path: Path, service: str, config: str = LAYERED_CONFIG) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/application/__init__.py": "",
            "app/infra/__init__.py": "",
            "app/infra/db.py": "",
            "app/application/service.py": service,
        },
    )


_IMPORT_POLICY = (
    "style: {imports: absolute}\n"
    f"rules: {{{FACADE_IMPORT}: on, {IMPORT_STYLE}: on}}\n"
)
_MISPLACED_POLICY = (
    f"rules: {{{FACADE_IMPORT}: on}}\n"
    "overrides:\n"
    f"  api: {{match: pkg.sub, rules: {{{IMPORT_STYLE}: on}}}}\n"
    "  other: {match: pkg.other, style: {imports: absolute}}\n"
)
_DEPENDENT_ENTRIES = {
    "facade": (_IMPORT_POLICY, UNCOVERED_FACADE, "modules: [pkg.sub]"),
    "evidence": (_IMPORT_POLICY, FACADE_IMPORT, "modules: ['pkg.*']"),
    "policy": (_MISPLACED_POLICY, MISSING_POLICY, "paths: [smelt.yml]"),
}


def _dependent(
    tmp_path: Path, policy: str, *, ignored: str, scope: str, callers: tuple[str, ...]
) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {source_roots: [.], root_packages: [pkg]}\n"
                f"{policy}ignore:\n  - rule: {ignored}\n    {scope}\n"
                "    reason: Deliberate.\n"
            ),
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "",
            "pkg/sub/a.py": "thing = 1\n",
            "pkg/other/__init__.py": "",
            "pkg/api.py": "",
            "pkg/cli.py": "",
            **{f"pkg/{name}.py": "from pkg.sub.a import thing\n" for name in callers},
        },
    )


def _dependent_entry(tmp_path: Path, entry: str) -> Path:
    policy, ignored, scope = _DEPENDENT_ENTRIES[entry]
    callers = () if entry == "policy" else ("api", "cli", "web")
    return _dependent(tmp_path, policy, ignored=ignored, scope=scope, callers=callers)


class TestGatewayFixture:
    def test_reports_every_dependency_violation(self) -> None:
        outcome = check(FIXTURES / "gateway")

        assert codes_at(outcome.report.violations) == GATEWAY_EXPECTED
        assert outcome.report.modules == 21

    def test_paths_restrict_reporting(self) -> None:
        found = violations(
            FIXTURES / "gateway",
            CheckOptions(paths=("src/gateway/features/voice/api",)),
        )

        assert {v.path for v in found} == {"src/gateway/features/voice/api/routes.py"}


class TestRuleSelection:
    def test_an_enabled_rule_blocks_the_check(self, tmp_path: Path) -> None:
        config = (
            LAYERED_POLICY + "rules:\n  architecture/forbidden-layer-dependency: on\n"
        )
        root = _layered(tmp_path, "from app.infra import db\n", config)

        outcome = check(root)

        assert [v.code for v in outcome.report.violations] == [
            "architecture/forbidden-layer-dependency"
        ]
        assert outcome.report.failed

    def test_an_explicit_off_prevents_a_policy_finding(self, tmp_path: Path) -> None:
        config = (
            LAYERED_POLICY + "rules: {architecture/forbidden-layer-dependency: off}\n"
        )
        root = _layered(tmp_path, "from app.infra import db\n", config)

        assert not check(root).report.failed

    def test_legacy_module_map_points_to_the_migration(self, tmp_path: Path) -> None:
        config = LAYERED_CONFIG.replace(
            "architecture:\n",
            "architecture:\n  modules: {app.infra.db: infrastructure}\n",
        )
        root = _layered(tmp_path, "", config)

        with pytest.raises(ConfigError, match="smelt config migrate") as caught:
            check(root)

        [issue] = caught.value.issues
        assert issue.path == "architecture.modules"
        assert "architecture.layers.<layer>.modules" in issue.message
        assert "docs/upgrading.md" in str(caught.value)

    def test_rule_turned_off(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path,
            "from app.infra import db\n",
            LAYERED_POLICY + "rules:\n  architecture/forbidden-layer-dependency: off\n",
        )

        assert violations(root) == []

    def test_ignore_option(self, tmp_path: Path) -> None:
        root = _layered(tmp_path, "from app.infra import db\n")

        assert violations(root, CheckOptions(ignore=("architecture",))) == []

    def test_unknown_rule_in_config(self, tmp_path: Path) -> None:
        root = _layered(tmp_path, "", LAYERED_POLICY + "rules:\n  SMT199: off\n")

        with pytest.raises(ConfigError, match='unknown rule "SMT199"'):
            check(root)

    def test_rule_configured_by_name(self, tmp_path: Path) -> None:
        config = (
            LAYERED_POLICY + "rules:\n  architecture/forbidden-layer-dependency: on\n"
        )
        root = _layered(tmp_path, "from app.infra import db\n", config)

        found = violations(root)

        assert [v.code for v in found] == ["architecture/forbidden-layer-dependency"]

    def test_unknown_rule_name_suggests_a_match(self, tmp_path: Path) -> None:
        config = (
            LAYERED_POLICY + "rules:\n  architecture/forbidden-layer-dependenc: off\n"
        )
        root = _layered(tmp_path, "", config)

        with pytest.raises(
            ConfigError, match='did you mean "architecture/forbidden-layer-dependency"'
        ):
            check(root)

    def test_rule_configured_by_code_and_name(self, tmp_path: Path) -> None:
        config = (
            LAYERED_POLICY
            + "rules:\n  architecture/forbidden-layer-dependency: off\n  architecture/forbidden-layer-dependency: on\n"
        )
        root = _layered(tmp_path, "", config)

        with pytest.raises(
            ConfigError,
            match="duplicate key",
        ):
            check(root)


class TestIgnoreEntries:
    def test_module_glob(self, tmp_path: Path) -> None:
        config = LAYERED_CONFIG + (
            "ignore:\n  - rule: architecture/forbidden-layer-dependency\n    modules: ['app.application.**']\n    reason: legacy\n"
        )
        root = _layered(tmp_path, "from app.infra import db\n", config)

        assert violations(root) == []

    def test_path_glob(self, tmp_path: Path) -> None:
        config = LAYERED_CONFIG + (
            "ignore:\n  - rule: architecture\n    paths: ['app/application/*.py']\n    reason: legacy\n"
        )
        root = _layered(tmp_path, "from app.infra import db\n", config)

        assert violations(root) == []

    def test_report_counts_the_findings_an_entry_hides(self, tmp_path: Path) -> None:
        root = _layered(tmp_path, _TWO_IMPORTS, LAYERED_CONFIG + _IGNORE_SERVICE)

        report = check(root).report

        assert report.violations == ()
        assert (report.ignored, report.suppressed) == (2, 0)
        assert report.summary.ignored == 2

    def test_coverage_lists_each_entry_with_its_count_and_reason(
        self, tmp_path: Path
    ) -> None:
        root = _layered(tmp_path, _TWO_IMPORTS, LAYERED_CONFIG + _IGNORE_SERVICE)

        coverage = coverage_of(check(root).report)

        assert coverage["ignores"] == [
            {
                "key": "ignore[0]",
                "source": "smelt.yml",
                "rule": "architecture/forbidden-layer-dependency",
                "modules": [],
                "paths": ["app/application/service.py"],
                "reason": "legacy",
                "ignored": 2,
                "ignored_by_path": {"app/application/service.py": 2},
            }
        ]

    def test_a_finding_counts_on_the_first_entry_that_hides_it(
        self, tmp_path: Path
    ) -> None:
        config = (
            LAYERED_CONFIG
            + _IGNORE_SERVICE
            + "  - rule: architecture\n    modules: [app.application.**]\n    reason: layered later\n"
        )
        root = _layered(tmp_path, _TWO_IMPORTS, config)

        report = check(root).report

        assert report.ignored == 2
        assert [entry["ignored"] for entry in coverage_of(report)["ignores"]] == [2, 0]
        assert report.coverage is not None
        first, second = report.coverage.ignores
        assert first.ignored_by_path == {"app/application/service.py": 2}
        assert second.ignored_by_path == {}

    def test_an_entry_that_hides_nothing_is_unused(self, tmp_path: Path) -> None:
        config = _UNUSED_AUDITED + _IGNORE_SERVICE.replace("service.py", "missing.py")
        root = _layered(tmp_path, "from app.infra import db\n", config)

        found = violations(root)

        assert [(v.code, v.path, v.line, v.message) for v in found] == [
            (
                "architecture/forbidden-layer-dependency",
                "app/application/service.py",
                1,
                found[0].message,
            ),
            (
                "meta/unused-suppression",
                "smelt.yml",
                None,
                "unused ignore entry ignore[0] (architecture/forbidden-layer-dependency)",
            ),
        ]
        assert found[1].fix is None

    @pytest.mark.parametrize(
        "options",
        [
            CheckOptions(paths=("app/application",)),
            CheckOptions(select=("meta/unused-suppression",)),
        ],
        ids=["path-limited", "rule-not-run"],
    )
    def test_an_incomplete_run_does_not_judge_entries(
        self, tmp_path: Path, options: CheckOptions
    ) -> None:
        config = _UNUSED_AUDITED + _IGNORE_SERVICE.replace("service.py", "missing.py")
        root = _layered(tmp_path, "", config)

        found = violations(root, options)

        assert [v.code for v in found if v.code == "meta/unused-suppression"] == []

    @pytest.mark.parametrize("entry", ["facade", "evidence", "policy"])
    def test_a_complete_run_uses_entries_of_dependent_rules(
        self, tmp_path: Path, entry: str
    ) -> None:
        root = _dependent_entry(tmp_path, entry)

        assert violations(root) == []

    @pytest.mark.parametrize(
        ("entry", "options"),
        [
            ("facade", CheckOptions(ignore=(FACADE_IMPORT,))),
            ("facade", CheckOptions(select=(IMPORT_STYLE, UNUSED))),
            ("facade", CheckOptions(select=(UNCOVERED_FACADE, UNUSED))),
            ("evidence", CheckOptions(select=(FACADE_IMPORT, UNUSED))),
            ("evidence", CheckOptions(ignore=(UNCOVERED_FACADE,))),
            ("policy", CheckOptions(ignore=(IMPORT_STYLE,))),
            ("policy", CheckOptions(select=(FACADE_IMPORT, UNUSED))),
        ],
        ids=[
            "facade-import-ignored",
            "facade-not-selected",
            "facade-import-not-selected",
            "reader-of-the-evidence-not-selected",
            "reader-of-the-evidence-ignored",
            "rule-without-policy-ignored",
            "missing-policy-not-selected",
        ],
    )
    def test_a_run_without_a_rule_the_entry_depends_on_does_not_judge_it(
        self, tmp_path: Path, entry: str, options: CheckOptions
    ) -> None:
        root = _dependent_entry(tmp_path, entry)

        assert violations(root, options) == []

    @pytest.mark.parametrize("rule", [UNCOVERED_FACADE, FACADE_IMPORT, MISSING_POLICY])
    def test_a_complete_run_reports_an_unused_entry_of_a_meta_rule(
        self, tmp_path: Path, rule: str
    ) -> None:
        root = _dependent(
            tmp_path,
            _IMPORT_POLICY,
            ignored=rule,
            scope="modules: [pkg.api]",
            callers=(),
        )

        found = [v.message for v in violations(root) if v.code == UNUSED]

        assert found == [f"unused ignore entry ignore[0] ({rule})"]

    def test_a_member_entry_is_named_by_its_member(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["packages/*"]\n',
                "smelt.yml": (
                    "version: 5\nproject: {workspace: uv, source_roots: [src]}\n"
                    "rules: {complexity/excess-positional-parameters: on}\n"
                ),
                "packages/core/smelt.yml": (
                    "ignore:\n  - rule: complexity/excess-positional-parameters\n"
                    "    paths: [src/core/api.py]\n    reason: External signature.\n"
                ),
                "packages/core/src/core/__init__.py": "",
                "packages/core/src/core/api.py": "def f(a, b, c, d, e, g):\n    return 1\n",
            },
        )

        report = check(tmp_path).report

        assert report.ignored == 1
        [entry] = coverage_of(report)["ignores"]
        assert (entry["key"], entry["source"], entry["ignored"]) == (
            "members.packages/core.ignore[0]",
            "packages/core/smelt.yml",
            1,
        )


_ANALYZED_MEMBER = "[a/src/alpha/gone.py]"
_SELF_RETURN = "typing/prefer-self-return"


def _workspace(tmp_path: Path, *, project: str, rule: str, scope: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                f"version: 5\nproject: {{workspace: uv, {project}}}\n"
                f"rules: {{{_SELF_RETURN}: on, {POSITIONAL}: on, "
                f"{DUPLICATE_ENUM}: on, {FILE_NAME}: on}}\n"
                "style: {file_naming: {yaml_extension: yml}}\n"
                f"ignore:\n  - {{rule: {rule}, {scope}, reason: Probe.}}\n"
            ),
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["a", "b"]\n',
            "a/src/alpha/__init__.py": "",
            "b/src/beta/__init__.py": "",
        },
    )


class TestIgnoreEntriesOfAWorkspace:
    @pytest.mark.parametrize(
        ("rule", "scope"),
        [
            (_SELF_RETURN, f"paths: {_ANALYZED_MEMBER}"),
            (_SELF_RETURN, "modules: [alpha.gone]"),
            (FILE_NAME, "paths: [a/gone.yaml]"),
        ],
        ids=["path", "module", "file-name"],
    )
    def test_an_entry_of_an_analyzed_member_is_judged(
        self, tmp_path: Path, rule: str, scope: str
    ) -> None:
        root = _workspace(
            tmp_path, project="root_packages: [alpha]", rule=rule, scope=scope
        )

        report = check(root).report

        assert [v.message for v in report.violations] == [
            f"unused ignore entry ignore[0] ({rule})"
        ]
        assert "unjudged_ignores" not in coverage_of(report)

    @pytest.mark.parametrize(
        ("rule", "scope"),
        [
            (_SELF_RETURN, "paths: [b/src/beta/gone.py]"),
            (_SELF_RETURN, "paths: ['*/src/**/gone.py']"),
            (_SELF_RETURN, "modules: [beta.gone]"),
            (_SELF_RETURN, "modules: ['**.gone']"),
            (POSITIONAL, f"paths: {_ANALYZED_MEMBER}"),
            (DUPLICATE_ENUM, f"paths: {_ANALYZED_MEMBER}"),
            ("modeling", f"paths: {_ANALYZED_MEMBER}"),
        ],
        ids=[
            "path-in-omitted-member",
            "path-glob",
            "module-in-omitted-member",
            "module-glob",
            "signature-may-match-omitted-protocol",
            "rule-reads-other-modules",
            "family-reads-other-modules",
        ],
    )
    def test_an_entry_an_omitted_member_may_need_is_named_instead(
        self, tmp_path: Path, rule: str, scope: str
    ) -> None:
        root = _workspace(
            tmp_path, project="root_packages: [alpha]", rule=rule, scope=scope
        )

        report = check(root).report

        assert report.violations == ()
        assert coverage_of(report)["unjudged_ignores"] == {
            "entries": ["ignore[0]"],
            "members": [
                {"path": "b", "reason": "not in project.root_packages: beta"},
            ],
        }

    @pytest.mark.parametrize("rule", [_SELF_RETURN, POSITIONAL, DUPLICATE_ENUM])
    @pytest.mark.parametrize("roots", ["[alpha, beta]", "[alpha]"])
    def test_a_package_excluded_with_a_reason_does_not_count_as_omitted(
        self, tmp_path: Path, rule: str, roots: str
    ) -> None:
        exclusion = "{path: b/src/beta/**, reason: Generated.}"
        root = _workspace(
            tmp_path,
            project=f"root_packages: {roots}, exclude: [{exclusion}]",
            rule=rule,
            scope=f"paths: {_ANALYZED_MEMBER}",
        )

        found = violations(root)

        assert [v.message for v in found] == [f"unused ignore entry ignore[0] ({rule})"]

    def test_a_package_excluded_without_a_reason_counts_as_omitted(
        self, tmp_path: Path
    ) -> None:
        root = _workspace(
            tmp_path,
            project="root_packages: [alpha, beta], exclude: [b/src/beta/**]",
            rule=DUPLICATE_ENUM,
            scope=f"paths: {_ANALYZED_MEMBER}",
        )

        report = check(root).report

        assert report.violations == ()
        assert coverage_of(report)["unjudged_ignores"]["entries"] == ["ignore[0]"]


_SIX_PARAMETERS = "def f(a, b, c, d, e, g):\n    return 1\n"


def _patterns(tmp_path: Path, scope: str, **files: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                f"rules: {{{POSITIONAL}: on}}\n"
                f"ignore:\n  - {{rule: {POSITIONAL}, {scope}, reason: Signature.}}\n"
            ),
            "app/__init__.py": "",
            "app/api.py": _SIX_PARAMETERS,
            **files,
        },
    )


def _unused_pattern(kind: str, pattern: str, key: str = "ignore[0]") -> str:
    return f'unused {kind} "{pattern}" in ignore entry {key} ({POSITIONAL})'


class TestUnusedPatternsOfAnIgnoreEntry:
    @pytest.mark.parametrize(
        ("scope", "unused"),
        [
            ("paths: [app/api.py, app/gone.py]", [("path", "app/gone.py")]),
            ("modules: [app.gone, app.api]", [("module", "app.gone")]),
            (
                "paths: [app/api.py, app/__init__.py], modules: [app.gone]",
                [("module", "app.gone"), ("path", "app/__init__.py")],
            ),
            ("paths: [app/api.py, 'app/*.py']", []),
            ("paths: [app/api.py], modules: ['app.**']", []),
        ],
        ids=["path", "module", "both", "overlapping-paths", "overlapping-module"],
    )
    def test_each_pattern_that_hides_nothing_is_named(
        self, tmp_path: Path, scope: str, unused: list[tuple[str, str]]
    ) -> None:
        root = _patterns(tmp_path, scope)

        found = violations(root)

        assert [(v.code, v.path, v.message) for v in found] == [
            (UNUSED, "smelt.yml", _unused_pattern(kind, pattern))
            for kind, pattern in unused
        ]

    def test_an_entry_without_a_used_pattern_keeps_one_finding(
        self, tmp_path: Path
    ) -> None:
        root = _patterns(tmp_path, "paths: [app/gone.py], modules: [app.gone]")

        found = [v.message for v in violations(root) if v.code == UNUSED]

        assert found == [f"unused ignore entry ignore[0] ({POSITIONAL})"]

    def test_a_pattern_that_only_leaves_out_evidence_is_used(
        self, tmp_path: Path
    ) -> None:
        root = _dependent(
            tmp_path,
            _IMPORT_POLICY,
            ignored=FACADE_IMPORT,
            scope="modules: [pkg.api, pkg.gone]",
            callers=("api", "cli", "web"),
        )

        [found] = violations(root)

        assert found.message == (
            f'unused module "pkg.gone" in ignore entry ignore[0] ({FACADE_IMPORT})'
        )

    @pytest.mark.parametrize(
        "options",
        [
            CheckOptions(paths=("app",)),
            CheckOptions(select=(UNUSED,)),
            CheckOptions(ignore=(POSITIONAL,)),
        ],
        ids=["path-limited", "rule-not-selected", "rule-ignored"],
    )
    def test_an_incomplete_run_does_not_judge_patterns(
        self, tmp_path: Path, options: CheckOptions
    ) -> None:
        root = _patterns(tmp_path, "paths: [app/api.py, app/gone.py]")

        assert violations(root, options) == []

    def test_an_inherited_entry_is_judged_in_its_own_file(self, tmp_path: Path) -> None:
        root = _patterns(tmp_path, "paths: [app/api.py, app/gone.py]")
        (root / "smelt.yml").rename(root / "base.yml")
        write_project(root, {"smelt.yml": "version: 5\nextends: base.yml\n"})

        [found] = violations(root)

        assert (found.path, found.message) == (
            "base.yml",
            _unused_pattern("path", "app/gone.py"),
        )

    def test_a_member_entry_is_judged_by_pattern(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["packages/*"]\n',
                "smelt.yml": (
                    "version: 5\nproject: {workspace: uv, source_roots: [src]}\n"
                    f"rules: {{{POSITIONAL}: on}}\n"
                ),
                "packages/core/smelt.yml": (
                    f"ignore:\n  - rule: {POSITIONAL}\n"
                    "    paths: [src/core/api.py, src/core/gone.py]\n"
                    "    reason: External signature.\n"
                ),
                "packages/core/src/core/__init__.py": "",
                "packages/core/src/core/api.py": _SIX_PARAMETERS,
            },
        )

        [found] = violations(tmp_path)

        assert (found.path, found.message) == (
            "packages/core/smelt.yml",
            _unused_pattern(
                "path",
                "packages/core/src/core/gone.py",
                "members.packages/core.ignore[0]",
            ),
        )

    def test_an_entry_an_omitted_member_may_need_keeps_its_patterns(
        self, tmp_path: Path
    ) -> None:
        root = _workspace(
            tmp_path,
            project="root_packages: [alpha]",
            rule=POSITIONAL,
            scope="paths: [a/src/alpha/api.py, b/src/beta/gone.py]",
        )
        write_project(root, {"a/src/alpha/api.py": _SIX_PARAMETERS})

        report = check(root).report

        assert (report.ignored, report.violations) == (1, ())
        assert coverage_of(report)["unjudged_ignores"]["entries"] == ["ignore[0]"]


class TestSuppressions:
    @pytest.mark.parametrize("kind", ["assertion", "assignment", "return"])
    def test_interior_expression_exception_survives_ruff(
        self, tmp_path: Path, kind: str
    ) -> None:
        expression = (
            "(\n    service._state()\n"
            "    is None  # smelt: ignore[tests/private-access] -- deliberate internal seam\n)\n"
        )
        statement = {
            "assertion": "assert " + expression,
            "assignment": "result = " + expression,
            "return": "return " + expression,
        }[kind]
        source = (
            "import app.service as service\ndef test_state():\n"
            + textwrap.indent(statement, "    ")
            + "    service._state()\n"
        )
        formatted = subprocess.run(
            [sys.executable, "-m", "ruff", "format", "-"],
            input=source,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert formatted.returncode == 0, formatted.stderr
        write_project(
            tmp_path,
            {
                "smelt.yml": (
                    "version: 5\nproject: {root_packages: [app]}\n"
                    "rules: {tests/private-access: on, meta/unused-suppression: on}\n"
                ),
                "app/__init__.py": "",
                "app/service.py": "def _state(): return None\n",
                "tests/test_service.py": formatted.stdout,
            },
        )

        outcome = check(tmp_path)

        assert outcome.report.suppressed == 1
        [remaining] = outcome.report.violations
        assert remaining.code == "tests/private-access"
        assert remaining.line == len(formatted.stdout.splitlines())

    def test_ruff_format_preserves_a_definition_exception(self, tmp_path: Path) -> None:
        source = "def public_function(first_parameter: int, second_parameter: int, third_parameter: int):  # smelt: ignore[visibility/prefer-private-symbol] -- deliberate external API\n    return first_parameter\n\n\nprint(public_function(1, 2, 3))\n"
        write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: on}\n",
                "app/__init__.py": "",
                "app/api.py": source,
            },
        )
        assert check(tmp_path).report.suppressed == 1
        formatted = subprocess.run(
            [sys.executable, "-m", "ruff", "format", "--line-length", "40", "-"],
            input=source,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert formatted.returncode == 0, formatted.stderr
        assert formatted.stdout != source
        (tmp_path / "app/api.py").write_text(formatted.stdout, encoding="utf-8")

        outcome = check(tmp_path)
        assert outcome.report.violations == ()
        assert outcome.report.suppressed == 1

    def test_signature_suppression_does_not_cover_function_body(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: on, idioms/bundled-instance-assignment: on}\n",
                "app/__init__.py": "",
                "app/worker.py": "class Worker:\n    def helper(\n        self,\n    ):  # smelt: ignore[visibility/prefer-private-symbol] -- deliberate API\n        self.first = self.second = 0\n    def run(self):\n        self.helper()\nWorker().run()\n",
            },
        )
        outcome = check(tmp_path)

        assert outcome.report.suppressed == 1
        assert {(v.code, v.line) for v in outcome.report.violations} == {
            ("idioms/bundled-instance-assignment", 5),
            ("visibility/prefer-private-symbol", 5),
        }

    @pytest.mark.parametrize("comment_line", ["opening", "closing"])
    def test_multiline_statement_suppression_survives_formatting(
        self, tmp_path: Path, comment_line: str
    ) -> None:
        comment = (
            "  # smelt: ignore[architecture/forbidden-layer-dependency] -- migration"
        )
        source = (
            "from app.infra import ("
            + (comment if comment_line == "opening" else "")
            + "\n    db,\n)"
            + (comment if comment_line == "closing" else "")
            + "\n"
        )
        outcome = check(_layered(tmp_path, source))

        assert outcome.report.violations == ()
        assert outcome.report.suppressed == 1

    def test_statement_suppression_does_not_cover_the_next_statement(
        self, tmp_path: Path
    ) -> None:
        source = "from app.infra import (\n    db,\n)  # smelt: ignore[architecture/forbidden-layer-dependency] -- migration\nfrom app.infra import db\n"
        outcome = check(_layered(tmp_path, source))

        assert [(v.code, v.line) for v in outcome.report.violations] == [
            ("architecture/forbidden-layer-dependency", 4)
        ]
        assert outcome.report.suppressed == 1

    def test_inline_suppression_with_reason(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path,
            "from app.infra import db  # smelt: ignore[architecture/forbidden-layer-dependency] -- migrating\n",
        )

        outcome = check(root)

        assert outcome.report.violations == ()
        assert outcome.report.suppressed == 1

    def test_suppression_without_reason(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path,
            "from app.infra import db  # smelt: ignore[architecture/forbidden-layer-dependency]\n",
        )

        assert codes_at(violations(root)) == [
            (
                "architecture/forbidden-layer-dependency",
                "app/application/service.py",
                1,
            ),
            ("meta/missing-suppression-reason", "app/application/service.py", 1),
        ]

    @pytest.mark.parametrize(
        "directive",
        [
            "ignore-file[architecture/forbidden-layer-dependency] -- generated",
            "ignore[ARC001] -- old code",
            "ignore[ARC] -- prefix",
            "ignore[architecture] -- family",
            "ignore -- blanket",
            "ignore[architecture/forbidden-layer-dependency, architecture/import-cycle] -- mixed",
            "ignore[architecture/forbidden-layer-dependency] --  ",
            "ignore-next[architecture/forbidden-layer-dependency] -- trailing code",
        ],
    )
    def test_invalid_exception_never_hides_the_original_finding(
        self, tmp_path: Path, directive: str
    ) -> None:
        root = _layered(tmp_path, f"from app.infra import db  # smelt: {directive}\n")
        assert [
            v.code
            for v in violations(
                root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
            )
        ] == ["architecture/forbidden-layer-dependency"]
        result = check(root).report
        assert result.suppressed == 0
        assert {v.code for v in result.violations} == {
            "architecture/forbidden-layer-dependency",
            "meta/missing-suppression-reason"
            if directive.endswith("  ")
            else "meta/unused-suppression",
        }

    def test_unused_suppression(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path,
            "import os  # smelt: ignore[architecture/forbidden-layer-dependency] -- stale\n",
        )

        [found] = violations(root)

        assert (found.code, found.message) == (
            "meta/unused-suppression",
            "unused suppression (architecture/forbidden-layer-dependency)",
        )

    def test_rule_name_suppresses_its_finding(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path,
            "from app.infra import db  "
            "# smelt: ignore[architecture/forbidden-layer-dependency] -- migration\n",
        )

        outcome = check(root)

        assert outcome.report.suppressed == 1
        assert outcome.report.violations == ()

    def test_focused_suppression_audit_uses_the_configured_rules(
        self, tmp_path: Path
    ) -> None:
        root = _positional(
            tmp_path,
            f"x = 1  # smelt: ignore[{POSITIONAL}] -- Gone.\n"
            "y = 2  # smelt: ignore[architecture/unknown-layer] -- Gone.\n"
            f"def ok(a, b, c, d, e, f): ...  # smelt: ignore[{POSITIONAL}] -- API.\n"
            "def unrelated(a, b, c, d, e, f): ...\n",
        )
        focused = violations(root, CheckOptions(select=(UNUSED,)))
        assert [(v.code, v.line) for v in focused] == [(UNUSED, 1), (UNUSED, 2)]
        assert focused == [v for v in violations(root) if v.code == UNUSED]

    def test_suppression_for_unselected_rule_is_not_unused(
        self, tmp_path: Path
    ) -> None:
        root = _layered(
            tmp_path,
            "import os  # smelt: ignore[architecture/import-cycle] -- x\n",
            LAYERED_POLICY + "rules:\n  architecture/import-cycle: on\n",
        )

        assert (
            violations(
                root,
                CheckOptions(
                    select=(
                        "architecture/forbidden-layer-dependency",
                        "meta/unused-suppression",
                    )
                ),
            )
            == []
        )

    @pytest.mark.parametrize(
        ("rule", "position", "remaining"),
        [
            (FORBIDDEN, "header", [(PRIVATE, 2), (PRIVATE, 3)]),
            (FORBIDDEN, "name", [(PRIVATE, 2), (PRIVATE, 3)]),
            (FORBIDDEN, "closing", [(PRIVATE, 2), (PRIVATE, 3)]),
            (FORBIDDEN, "before", [(PRIVATE, 3), (PRIVATE, 4)]),
            (PRIVATE, "header", [(FORBIDDEN, 1)]),
            (PRIVATE, "name", [(FORBIDDEN, 1), (PRIVATE, 3)]),
            (PRIVATE, "closing", [(FORBIDDEN, 1)]),
            (PRIVATE, "before", [(FORBIDDEN, 2)]),
        ],
    )
    def test_multiline_import_directive_covers_its_statement_or_name(
        self,
        tmp_path: Path,
        rule: str,
        position: str,
        remaining: list[tuple[str, int]],
    ) -> None:
        directive = f"  # smelt: ignore[{rule}] -- seam"
        source = (
            (f"# smelt: ignore-next[{rule}] -- seam\n" if position == "before" else "")
            + "from app.feat._x import ("
            + (directive if position == "header" else "")
            + "\n    a,"
            + (directive if position == "name" else "")
            + "\n    b,\n)"
            + (directive if position == "closing" else "")
            + "\n"
        )

        outcome = check(_contracted(tmp_path, source))

        assert codes_at(outcome.report.violations) == [
            (code, "tests/conftest.py", line) for code, line in remaining
        ]
        assert outcome.report.suppressed == 3 - len(remaining)

    def test_name_directive_leaves_the_import_of_another_name(
        self, tmp_path: Path
    ) -> None:
        source = (
            "from app.feat import (\n"
            f"    _x,  # smelt: ignore[{FORBIDDEN}] -- seam\n"
            "    _y,\n)\n"
        )

        [finding] = violations(
            _contracted(tmp_path, source), CheckOptions(select=(FORBIDDEN,))
        )

        assert (finding.line, finding.target_module) == (1, "app.feat._y")

    @pytest.mark.parametrize(
        "between",
        ["", "# Python supplies every import argument.\n", "@decorator\n"],
    )
    def test_directive_before_a_definition_covers_its_header(
        self, tmp_path: Path, between: str
    ) -> None:
        source = (
            f"# smelt: ignore-next[{POSITIONAL}] -- Python supplies all six.\n"
            f"{between}@decorator\ndef load(a, b, c, d, e, f):\n"
            "    return a\ndef other(a, b, c, d, e, f):\n    return a\n"
        )

        outcome = check(_positional(tmp_path, source))

        assert [v.code for v in outcome.report.violations] == [POSITIONAL]
        assert outcome.report.violations[0].line == source.count("\n") - 1
        assert outcome.report.suppressed == 1

    @pytest.mark.parametrize(
        ("directive", "hint"),
        [
            (f"# smelt: ignore[{POSITIONAL}] -- seam\n", "ignore-next"),
            (f"# smelt: ignore-next[{POSITIONAL}] -- seam\n\n", "directly above"),
        ],
    )
    def test_misplaced_directive_names_the_line_of_the_finding(
        self, tmp_path: Path, directive: str, hint: str
    ) -> None:
        source = directive + "def load(a, b, c, d, e, f):\n    return a\n"

        unused, finding = sorted(
            violations(_positional(tmp_path, source)), key=lambda v: v.line or 0
        )

        line = source.count("\n") - 1
        assert (finding.code, finding.line) == (POSITIONAL, line)
        assert (unused.code, unused.line) == ("meta/unused-suppression", 1)
        assert unused.expected is not None
        assert unused.expected["finding_line"] == line
        assert hint in (unused.hint or "")
        assert unused.fix is None

    def test_directive_before_a_statement_needs_a_reason(self, tmp_path: Path) -> None:
        source = (
            f"# smelt: ignore-next[{POSITIONAL}]\n"
            "def load(a, b, c, d, e, f):\n    return a\n"
        )

        found = violations(_positional(tmp_path, source))

        assert codes_at(found) == [
            ("meta/missing-suppression-reason", "app/api.py", 1),
            (POSITIONAL, "app/api.py", 2),
        ]

    def test_suppression_for_a_rule_that_is_off(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path,
            "import os  # smelt: ignore[architecture/unclassified-module] -- x\n",
            LAYERED_POLICY + "rules:\n  architecture/unclassified-module: off\n",
        )

        [found] = violations(root)

        assert found.message == "unused suppression (architecture/unclassified-module)"


_RETIRED_PREFIX = (
    "code prefixes and the imports family were removed. Use full rule names."
)
_FULL_NAME = "Use one full rule name from 'smelt rules'."


@pytest.mark.parametrize(
    ("identifier", "hint"),
    [
        ("XYZ999", f"XYZ999; {_RETIRED_PREFIX}"),
        ("arcx", _FULL_NAME),
        ("ARC0010", f"ARC0010; {_RETIRED_PREFIX}"),
        ("tests/no-such-finding", _FULL_NAME),
    ],
)
def test_unknown_suppression_identifiers_are_diagnosed_in_narrowed_checks(
    tmp_path: Path, identifier: str, hint: str
) -> None:
    root = _layered(tmp_path, f"import os  # smelt: ignore[{identifier}] -- reviewed\n")
    [finding] = violations(
        root,
        CheckOptions(
            select=(
                "architecture/forbidden-layer-dependency",
                "meta/unused-suppression",
            )
        ),
    )
    assert finding.code == "meta/unused-suppression"
    assert finding.expected == {"unknown_identifiers": [identifier]}
    assert finding.line == 1
    assert finding.hint == hint


def test_retired_rule_name_in_a_suppression_names_its_replacement(
    tmp_path: Path,
) -> None:
    root = _layered(
        tmp_path, "from app.infra import db  # smelt: ignore[layer-boundary] -- x\n"
    )

    unknown = next(
        finding
        for finding in violations(root)
        if finding.message.startswith("unknown suppression")
    )

    assert unknown.expected == {"unknown_identifiers": ["layer-boundary"]}
    assert "now part of architecture/forbidden-layer-dependency" in (unknown.hint or "")


def test_misspelled_rule_name_in_a_suppression_suggests_the_rule(
    tmp_path: Path,
) -> None:
    root = _layered(
        tmp_path,
        "import os  # smelt: ignore[architecture/forbidden-layer-dependenc] -- x\n",
    )

    [finding] = violations(
        root,
        CheckOptions(
            select=(
                "architecture/forbidden-layer-dependency",
                "meta/unused-suppression",
            )
        ),
    )

    assert finding.hint == (
        'architecture/forbidden-layer-dependenc (did you mean "architecture/forbidden-layer-dependency"?).'
    )


def test_unknown_identifier_invalidates_the_entire_list(tmp_path: Path) -> None:
    root = _layered(
        tmp_path,
        "from app.infra import db  # smelt: ignore[architecture/forbidden-layer-dependency, SMT999] -- reviewed\n",
    )
    outcome = check(root)
    assert outcome.report.suppressed == 0
    assert {finding.code for finding in outcome.report.violations} == {
        "architecture/forbidden-layer-dependency",
        "meta/unused-suppression",
    }


class TestDebt:
    def test_existing_debt_with_comments_remains_readable(self, tmp_path: Path) -> None:
        source = "from app.infra import db  # old comment\n"
        root = _layered(tmp_path, source, LAYERED_CONFIG + "debt: debt.json\n")
        [found] = check(root).unfiltered
        Debt(
            (
                DebtEntry(
                    fingerprint(found, source, legacy=True),
                    found.code,
                    found.path,
                    found.message,
                ),
            )
        ).write(root / "debt.json")

        assert check(root).report.in_debt == 1
        assert check(root).report.violations == ()

    def test_import_comments_do_not_invalidate_debt(self, tmp_path: Path) -> None:
        root = _layered(
            tmp_path, "from app.infra import db\n", LAYERED_CONFIG + "debt: debt.json\n"
        )
        outcome = check(root)
        Debt.from_violations(
            outcome.unfiltered,
            lambda v: outcome.context.files.line(v.path or "", v.line or 0),
        ).write(root / "debt.json")
        (root / "app/application/service.py").write_text(
            "from app.infra import db  # updated documentation\n", encoding="utf-8"
        )

        assert check(root).report.in_debt == 1
        assert check(root).report.violations == ()

    def test_known_violations_pass_and_survive_line_shifts(
        self, tmp_path: Path
    ) -> None:
        config = LAYERED_CONFIG + "debt: .smelt/debt.json\n"
        root = _layered(tmp_path, "from app.infra import db\n", config)
        outcome = check(root)
        Debt.from_violations(
            outcome.unfiltered,
            lambda v: outcome.context.files.line(v.path or "", v.line or 0),
        ).write(root / ".smelt" / "debt.json")
        (root / "app/application/service.py").write_text(
            "import os\n\n\nfrom app.infra import db\n"
        )

        shifted = check(root)

        assert shifted.report.violations == ()
        assert shifted.report.in_debt == 1

    def test_resolved_entries_are_reported(self, tmp_path: Path) -> None:
        config = LAYERED_CONFIG + "debt: debt.json\n"
        root = _layered(tmp_path, "", config)
        (root / "debt.json").write_text(
            json.dumps(
                {
                    "version": 3,
                    "violations": [
                        {
                            "fingerprints": ["abc"],
                            "rule": "architecture/forbidden-layer-dependency",
                            "path": "x.py",
                            "message": "gone",
                        }
                    ],
                }
            )
        )

        assert [v.code for v in violations(root)] == ["meta/resolved-debt"]


def test_retired_smt_code_in_a_suppression_names_its_family_code(
    tmp_path: Path,
) -> None:
    root = _layered(tmp_path, "import os  # smelt: ignore[SMT101] -- reviewed\n")

    [finding] = violations(
        root,
        CheckOptions(
            select=(
                "architecture/forbidden-layer-dependency",
                "meta/unused-suppression",
            )
        ),
    )

    assert finding.expected == {"unknown_identifiers": ["SMT101"]}
    assert finding.hint is not None
    assert "now part of architecture/forbidden-layer-dependency" in finding.hint
    assert "config migrate" not in finding.hint


PY313 = "from app.infra import db\n\n\ndef first[T = int](items: list[T]) -> T:\n    return items[0]\n"
PY314 = (
    "from app.infra import db\n\n\n"
    "def run() -> None:\n"
    "    try:\n"
    "        db.connect()\n"
    "    except ValueError, TypeError:\n"
    "        pass\n"
    "    template = t'{db}'\n"
)


def _syntax_project(tmp_path: Path, service: str, requires: str = ">=3.12") -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": LAYERED_CONFIG,
            "pyproject.toml": f'[project]\nname = "app"\nrequires-python = "{requires}"\n',
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/domain/service.py": service,
            "app/application/__init__.py": "",
            "app/infra/__init__.py": "",
            "app/infra/db.py": "",
        },
    )


class TestSyntaxError:
    def test_error_names_the_file_and_line(self, tmp_path: Path) -> None:
        root = _syntax_project(tmp_path, "def broken(:\n", requires=">=3.99")

        with pytest.raises(
            AnalysisError, match=r"^app/domain/service\.py:1: syntax error"
        ):
            violations(root)


class TestNewerSyntax:
    def test_utf8_bom_keeps_imports_and_line_numbers(self, tmp_path: Path) -> None:
        root = _syntax_project(tmp_path, "")
        (root / "app/domain/service.py").write_text(
            "from app.infra import db\n", encoding="utf-8-sig"
        )

        found = violations(
            root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
        )

        assert codes_at(found) == [
            ("architecture/forbidden-layer-dependency", "app/domain/service.py", 1)
        ]

    def test_type_parameter_defaults(self, tmp_path: Path) -> None:
        root = _syntax_project(tmp_path, PY313, requires=">=3.13")

        found = violations(
            root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
        )

        assert codes_at(found) == [
            ("architecture/forbidden-layer-dependency", "app/domain/service.py", 1)
        ]

    def test_template_strings_and_bare_except_tuples(self, tmp_path: Path) -> None:
        root = _syntax_project(tmp_path, PY314, requires=">=3.14")

        found = violations(
            root, CheckOptions(select=("architecture/forbidden-layer-dependency",))
        )

        assert codes_at(found) == [
            ("architecture/forbidden-layer-dependency", "app/domain/service.py", 1)
        ]
