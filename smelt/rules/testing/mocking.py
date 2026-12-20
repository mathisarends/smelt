from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class ForbiddenTestMock(Rule):
    scope = "test"
    activation = POLICIES["tests/forbidden-mock"]
    name = "tests/forbidden-mock"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A recognized mocking operation occurs in a test path that forbids mocks.",
        rationale="Domain tests can exercise real domain objects and injected fakes. This opt-in path policy rejects recognized unittest.mock constructors/patching, standard pytest-mock operations and pytest.MonkeyPatch setattr/delattr replacements, including setup fixtures. MonkeyPatch receivers can be the standard fixture, annotated instances, constructors, aliases or context() scopes. MonkeyPatch setenv/delenv, mapping and directory setup are not counted as collaborator replacements. It does not infer arbitrary test doubles or traverse fixture dependencies.",
        bad="from unittest.mock import Mock\ndef test_rule():\n    service = Mock()",
        good="def test_rule():\n    result = calculate_total([10, 20])\n    assert result == 30",
        fix="Use real domain objects or a small fake implementing the port. Keep boundary mocking in explicitly permitted test paths; use a reasoned suppression for an intentional exception.",
        canonical="Use real objects or small fakes instead of mocks",
        config=("tests.forbidden_mock_paths", "tests.quality_exclude"),
    )


class StringPatchTarget(Rule):
    scope = "test"
    name = "tests/string-patch-target"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A recognized patch call or decorator uses a literal string target.",
        rationale="String patch targets encode import paths that refactoring tools may not update. This opt-in convention checks unittest.mock and standard pytest-mock patch, patch.dict and patch.multiple literal targets, plus the dotted-target forms of pytest.MonkeyPatch setattr/delattr. Object/attribute forms are distinguished by their argument shape. It does not claim that object-based patching removes implementation coupling; variables and dynamically computed targets are outside this syntax check.",
        bad='from unittest.mock import patch\n@patch("app.service.Repository")\ndef test_run(repository): ...',
        good="def test_run():\n    repository = InMemoryRepository()\n    run(repository)\n    assert repository.saved == [42]",
        fix="Prefer an injected collaborator/fake. For deliberate boundary patching, use object-based patching where appropriate and patch the name looked up by the caller. No automatic rewrite is performed.",
        canonical="Inject fakes or patch objects instead of string targets",
        config=("rules", "tests.quality_exclude"),
    )


class ExcessiveTestPatches(Rule):
    scope = "test"
    activation = POLICIES["tests/excess-patches"]
    name = "tests/excess-patches"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A collected test exceeds its configured number of recognized patch calls.",
        rationale="Many replacements can indicate a test coupled to construction and internal calls. Count patch operations in decorators and the test body once per syntactic call, including patch.object. Nested helper bodies, fixtures and transitive calls are not attributed to callers. The limit is a configurable convention, not a proof that a test is bad.",
        bad='def test_run(mocker):\n    mocker.patch("app.one")\n    mocker.patch("app.two")',
        good="def test_run():\n    result = run(InMemoryRepository())\n    assert result.status == 'active'",
        fix="Reduce the scenario's dependencies or inject a fake. Keep a justified integration scenario with a reasoned exception rather than hiding patches inside helpers.",
        canonical="Keep patches per test within the limit; inject fakes instead",
        config=("rules", "tests.quality_exclude"),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        del target
        maximum = ctx.config.max_patches_per_test
        if maximum is None:
            return None
        if maximum == 0:
            return "Do not patch in tests; inject fakes instead"
        return f"Use at most {maximum} patches per test; inject fakes instead"


class DuplicateTestDouble(Rule):
    scope = "test"
    name = "tests/duplicate-test-double"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="Several test modules in one member define doubles of the same project port.",
        rationale=(
            "Each local implementation must be kept in step with the port. The "
            "review groups top-level classes in test_*.py and *_test.py that "
            "explicitly inherit the same project ABC or Protocol through a resolved "
            "import. It recognizes explicit ABC, ABCMeta and Protocol declarations. Shared "
            "support modules, structural implementations, function-local classes and "
            "mock specs do not count. The method sets can differ because the review "
            "looks for opportunities to share a contract; it cannot prove the doubles "
            "are interchangeable. Workspace members are considered independently."
        ),
        bad="""# test_create.py
class CreateStore(Store): ...
# test_update.py
class UpdateStore(Store): ...
# test_delete.py
class DeleteStore(Store): ...""",
        good="""# tests/support.py
class InMemoryStore(Store): ...
# tests import InMemoryStore and give it scenario data.""",
        fix="Share a compatible double in a support module or a conftest fixture. Keep scenario-specific behavior local when sharing would obscure the test.",
        canonical="Share compatible doubles of the same port across test modules",
        config=(
            "rules",
            "rules.tests/duplicate-test-double.min_modules",
            "tests.quality_exclude",
        ),
    )


class MissingMockSpec(Rule):
    scope = "test"
    name = "tests/missing-mock-spec"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A mock stands in for an object without specifying its interface.",
        rationale=(
            "An unrestricted mock can keep answering an attribute after it was "
            "removed from the real collaborator. This opt-in review follows recognized "
            "Mock, MagicMock, NonCallableMock, NonCallableMagicMock and AsyncMock "
            "constructions to direct reads or writes of collaborator attributes, also "
            "through fixtures that return or yield the mock, in the same file or a "
            "conftest.py; the finding stays on the construction. "
            "It also reports a SimpleNamespace that holds a mock or lambda, directly or "
            "in a nested namespace, when it is passed to a production constructor or "
            "function, directly or through a local name. "
            "Calls on the mock itself and its own control attributes are allowed. "
            "A positional spec, spec, spec_set or wraps satisfies the check. "
            "patch and mocker.patch without autospec stay out: the kind of object a "
            "string target names is unknown, and the patch rules already report those "
            "lines. The review leaves argument unpacking, autospec calls and mocks "
            "that helpers return to the reader. If the mock ban applies in the same "
            "check, it takes precedence."
        ),
        bad="gateway = AsyncMock()\ngateway.fetch.return_value = response",
        good="gateway = AsyncMock(spec=Gateway)\ngateway.fetch.return_value = response",
        fix="Pass the collaborator type as a spec or use create_autospec when the test also needs signature enforcement. Replace a SimpleNamespace stand-in with a fake of the collaborator's type or a specced mock.",
        canonical="Specify the interface of mocks used as collaborators",
        config=("rules", "tests.forbidden_mock_paths", "tests.quality_exclude"),
    )


class StubbedSubject(Rule):
    scope = "test"
    name = "tests/stubbed-subject"
    code = name
    category = Category.TESTS
    default_severity = Severity.WARNING
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test replaces a method or a private collaborator of the production object it exercises.",
        rationale=(
            "A test that stubs parts of the object it tests checks its own stubs, and it breaks when the object is restructured even if its behaviour stays the same. "
            "A replacement is an attribute assignment of a mock, lambda or test function, patch.object and mocker.patch.object, or monkeypatch.setattr and monkeypatch.delattr. "
            "Its receiver is a local name holding an instance of a project class, with the instance provenance of tests/private-access (constructors, __new__, annotations, fixtures and same-file helpers), or the project class itself. "
            "kind method replaces a method the class or its project bases define, public or private, including a private clock such as _now. "
            "kind private_collaborator replaces a chain whose first hop is a private attribute, such as pages._client.create_page, or a private field itself. "
            "The test must call another method on the same receiver afterwards, or on any instance of a replaced class; only constructing the class does not count, because the class may be an input to the code under test. "
            "Mock receivers, classes defined in tests and non-callable replacements such as a shorter timeout are not reported; a private collaborator may also be replaced by an instance of a test class. "
            "Spies are not reported either: a mock with wraps=, a side_effect that is the original, mocker.spy, and a function or lambda that calls the original it replaces observe the object rather than replace it. "
            "Public attributes that are not methods, attributes of unknown or runtime-decided classes, replacements in fixtures and helpers, unittest self attributes and module-level functions are not inferred."
        ),
        bad=(
            "async def test_create_page():\n"
            "    pages = Pages(client=Client(token='t'))\n"
            "    pages._client.create_page = AsyncMock(return_value=page)\n"
            "    await pages.create(title='Plan')\n"
            "    pages._client.create_page.assert_awaited_once_with(title='Plan')"
        ),
        good=(
            "async def test_create_page():\n"
            "    client = FakeClient()\n"
            "    await Pages(client=client).create(title='Plan')\n"
            "    assert client.pages == [Page(title='Plan')]"
        ),
        fix="Inject the collaborator through the constructor, as a fake or a mock with a spec, and assert the observable result. A replaced method of the subject usually hides a collaborator, such as a clock or a transport: extract it and inject it.",
        canonical="Inject collaborators instead of replacing parts of the object under test",
        smell="The test replaces part of the object it tests, so it checks its own stubs and breaks when the object is restructured.",
        no_smell="A deliberate seam test, such as forcing a rare failure path that no injected collaborator can reach; keep it with a reasoned suppression.",
        repair="Inject the replaced collaborator through the constructor and assert the observable result.",
        group_by=("seam",),
        subject="{test}",
        config=("rules", "tests.quality_exclude"),
    )
