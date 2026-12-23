from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ForbiddenTestImport(Rule):
    scope = "test"
    name = "tests/forbidden-test-import"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS, Index.IMPORTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A test or conftest.py imports another test module.",
        rationale=(
            "Renaming or splitting a test file can break unrelated tests that import its fixtures or helpers. "
            "Smelt resolves direct import and from statements, including relative imports, against discovered test modules. "
            "It reports each target once per statement, even when several names come from that module. "
            "Imports from conftest.py, support modules, production code and third-party packages are outside this rule. "
            "tests.quality_exclude applies to the importing file. Smelt does not follow re-exports or dynamic imports. "
            "It also misses the short name of a test module, such as from test_images import make_image, which works "
            "when pytest's pythonpath or import mode puts the test directory on sys.path."
        ),
        bad="from tests.test_images import make_image",
        good="from tests.images import make_image",
        fix=(
            "Put a shared pytest fixture in the nearest conftest.py common to its consumers. "
            "Request it by name in test parameters and remove the import. "
            "Put helpers, constants and fakes in a support module such as tests/images.py and import them from there. "
            "When tests/duplicate-test-double identifies copies of a fake, move the shared implementation "
            "to that support module so no test has to import another test."
        ),
        canonical="Share fixtures through conftest.py and import helpers from test support modules",
        config=("rules", "project.test_roots", "tests.quality_exclude"),
    )
