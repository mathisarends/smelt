from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


def mirror_path(ctx: AnalysisContext, module: str) -> str | None:
    root = module.split(".", 1)[0]
    for test_root in ctx.config.project.test_roots:
        if root in _member_roots(ctx, test_root.strip("/")):
            return _mirror_target(ctx, test_root.strip("/"), module)
    return None


def _common_depth(ctx: AnalysisContext, root: str, test_root: str) -> int:
    package = ctx.files.packages.get(root)
    if package is None:
        return 0
    depth = 0
    for left, right in zip(
        package.source_root.strip("/").split("/"), test_root.split("/"), strict=False
    ):
        if left != right or left in ("", "."):
            break
        depth += 1
    return depth


def _member_roots(ctx: AnalysisContext, test_root: str) -> list[str]:
    roots = ctx.config.project.root_packages
    shared = {root: _common_depth(ctx, root, test_root) for root in roots}
    best = max(shared.values(), default=0)
    if best == 0:
        return list(roots)
    return [root for root in roots if shared[root] == best]


def _mirror_target(ctx: AnalysisContext, test_root: str, module: str) -> str:
    root, *directories, name = module.split(".")
    path = "/".join(directories)
    relative = (
        ctx.config.tests.mirror.replace("{path}/", f"{path}/" if path else "")
        .replace("{path}", path)
        .replace("{module}", name)
        .replace("{root}", root)
    )
    return f"{test_root}/{relative}"


class MisplacedTestFile(Rule):
    scope = "test"
    activation = POLICIES["tests/misplaced-test"]
    name = "tests/misplaced-test"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A test file does not live where tests.layout expects it.",
        rationale=(
            "A predictable test location lets readers and agents find the tests of a "
            "module, and a test whose mirrored source no longer exists is left over from "
            "a rename or move. With `layout: mirror` the path decides: "
            "tests/billing/test_invoice.py needs app/billing/invoice.py, a package test "
            "tests/billing/test_billing.py needs app/billing/. With "
            "tests.mirror_suffixes: true, tests/billing/test_billing_refunds.py covers a "
            "topic of that package, and tests/billing/test___init__.py covers "
            "app/billing/__init__.py. Not every module needs a test. tests.mirror sets "
            "the convention, relative to the test root. tests.unmirrored lists the tests "
            "that cover no single module; every other rule still checks them."
        ),
        bad="tests/test_invoice.py            # layout: mirror, source app/billing/invoice.py",
        good="tests/billing/test_invoice.py",
        fix=(
            "Move or rename the file so its path mirrors the module it tests, merge it "
            "into that module's test, or name it after the package it tests as a "
            "whole. Put integration and end-to-end tests in a directory that "
            "tests.unmirrored lists. A missing mirrored "
            "source says nothing about whether the tested behaviour exists. Imports "
            "through package facades count as imports of the defining module. A move "
            "is suggested only when the test imports its subject (or is named exactly "
            "after it, marked `evidence: name`); otherwise `expected.candidates` lists "
            "the imported modules with their names and mirrored test paths to choose "
            "from, and two imported modules of the test's name stay undecided."
        ),
        canonical="Put test files where tests.layout expects them",
        config=(
            "tests.layout",
            "tests.mirror",
            "tests.mirror_suffixes",
            "tests.unmirrored",
            "project.test_roots",
        ),
    )
