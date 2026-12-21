import importlib
import inspect
import os
import pkgutil
import re
import subprocess
import sys
from pathlib import Path

import smelt.rules
from smelt.analysis.context import AnalysisContext, Index
from smelt.config import load_config
from smelt.config.models import SmeltConfig
from smelt.diagnostics.violation import Severity
from smelt.rules.base import GuideTarget, Rule, RuleContract
from smelt.rules.registry import build_rule_set
from tests.helpers import write_project

_RETIRED_QUALIFIERS = ("no-", "unnecessary-", "review-", "require-", "check-")


class TestBuiltins:
    def test_every_public_rule_implementation_is_registered(self) -> None:
        implementations = set()
        for info in pkgutil.walk_packages(smelt.rules.__path__, "smelt.rules."):
            module = importlib.import_module(info.name)
            for name, cls in inspect.getmembers(module, inspect.isclass):
                if (
                    cls.__module__ == info.name
                    and not name.startswith("_")
                    and cls is not Rule
                    and issubclass(cls, Rule)
                ):
                    implementations.add(cls)

        registered = {type(rule) for rule in build_rule_set().rules}
        assert implementations == registered, (
            "Register new rules in smelt/rules/registry.py; keep abstract helpers private",
            implementations ^ registered,
        )

    def test_every_rule_meets_the_catalog_contract(self) -> None:
        problems = [
            f"{rule.code}: {problem}"
            for rule in build_rule_set().rules
            for problem in _catalog_problems(rule)
        ]

        assert problems == []

    def test_integration_metadata_matches_its_package(self) -> None:
        rules = build_rule_set().rules
        assert rules
        for rule in rules:
            module = type(rule).__module__
            if rule.integration is None:
                assert ".integrations." not in module
                assert not rule.import_roots
                continue
            package = rule.integration.value.replace("-", "_")
            assert module.startswith(f"smelt.rules.integrations.{package}.")
            assert rule.import_roots

    def test_codes_are_unique(self) -> None:
        codes = [rule.code for rule in build_rule_set().rules]

        assert len(codes) == len(set(codes))

    def test_rules_are_sorted_by_code(self) -> None:
        rules = build_rule_set().rules

        assert [rule.code for rule in rules] == sorted(rule.code for rule in rules)


def test_lazy_selection_preserves_catalog_metadata() -> None:
    eager = build_rule_set()
    lazy = build_rule_set(lazy=True)
    assert {rule.code for rule in lazy.rules} == {rule.code for rule in eager.rules}
    assert lazy.rules
    for rule in lazy.rules:
        assert isinstance(rule, RuleContract)
        original = eager.by_code(rule.code)
        assert isinstance(original, Rule)
        assert isinstance(original, RuleContract)
        for attribute in (
            "name",
            "category",
            "default_severity",
            "requires",
            "scope",
            "integration",
            "import_roots",
            "enabled_by_default",
            "activation",
            "summary",
            "config",
            "before_edit",
        ):
            assert getattr(rule, attribute) == getattr(original, attribute)
        assert rule.explain() == original.explain()


def test_lazy_rules_give_the_instructions_of_their_implementations(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 3
                project: {root_packages: [app]}
                style: {docstrings: interfaces, comments: forbid}
                rules: {complexity/excess-positional-parameters: {severity: warning, max: 2}}
                """,
            "app/__init__.py": "",
            "app/service.py": "",
        },
    )
    ctx = AnalysisContext(tmp_path, load_config(tmp_path / "smelt.yml").config)
    target = GuideTarget("app.service", "app/service.py")
    eager, lazy = (
        {rule.code: rule.guide(ctx, target) for rule in rules.rules}
        for rules in (build_rule_set(), build_rule_set(lazy=True))
    )

    assert lazy == eager
    assert "at most 2 positional" in str(
        lazy["complexity/excess-positional-parameters"]
    )


def test_a_check_imports_no_rule_implementation(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app/__init__.py").write_text("def helper(): pass\n")
    (tmp_path / "smelt.yml").write_text(
        "version: 3\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: warning}\n"
    )
    script = """
import sys
from smelt.cli import main
assert main(['check']) == 0
assert 'smelt.rules.registry' in sys.modules
assert 'smelt.rules.structure.members' not in sys.modules
assert 'smelt.rules.testing.awaits' not in sys.modules
"""
    completed = subprocess.run(  # noqa: S603 - fixed Python regression script
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stderr


def _catalog_problems(rule: RuleContract) -> list[str]:
    family, _, finding = rule.name.partition("/")
    doc = rule.explain()
    checks = {
        "one public identifier": rule.code == rule.name,
        "name must start with its family": family == rule.category.value,
        "finding must be kebab-case": re.fullmatch(
            r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", finding
        ),
        "finding must not use a retired qualifier": not finding.startswith(
            _RETIRED_QUALIFIERS
        ),
        "default severity must be a Severity": isinstance(
            rule.default_severity, Severity
        ),
        "requires must be a frozenset of Index": isinstance(rule.requires, frozenset)
        and all(isinstance(index, Index) for index in rule.requires),
        "RuleDoc needs summary, rationale, bad, good, fix and canonical": all(
            value.strip()
            for value in (
                doc.summary,
                doc.rationale,
                doc.bad,
                doc.good,
                doc.fix,
                doc.canonical,
            )
        ),
        "canonical must be one instruction line without a final period": (
            "\n" not in doc.canonical and not doc.canonical.rstrip().endswith(".")
        ),
        "config paths must name SmeltConfig fields": all(
            path.split(".")[0] in SmeltConfig.model_fields for path in doc.config
        ),
        "smell, no_smell and repair must be single lines with a final period": all(
            "\n" not in text and text.endswith(".")
            for text in (doc.smell, doc.no_smell, doc.repair)
            if text
        ),
        "a rule brief needs both smell and no_smell": bool(doc.smell)
        == bool(doc.no_smell)
        and (not doc.repair or bool(doc.smell)),
        "subject must name expected keys in braces": not doc.subject
        or bool(re.search(r"\{[\w.]+\}", doc.subject)),
    }
    return [message for message, passed in checks.items() if not passed]
