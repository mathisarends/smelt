from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class DuplicateFixtureName(Rule):
    integration = Integration.PYTEST
    import_roots = frozenset({"pytest", "pytest_asyncio"})
    scope = "test"
    name = "tests/fixture-shadowing"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A module-level test fixture shadows an ancestor conftest fixture.",
        rationale=(
            "Tests requesting the same fixture name in different modules can run "
            "with different setup. This opt-in hint compares module-level "
            "pytest and pytest-asyncio fixtures to the nearest ancestor "
            "conftest.py that declares the same registered name. Literal name= "
            "aliases are honored. A local fixture that asks for the previous "
            "fixture by name is an intentional extension. Nested conftest "
            "overrides are also allowed. Dynamic aliases, fixtures registered "
            "by plugins, and class-local fixtures are outside the check."
        ),
        bad="import pytest\n\n# conftest.py already declares engine.\n@pytest.fixture\ndef engine():\n    return production_engine()",
        good="import pytest\n\n@pytest.fixture\ndef production_engine_fixture():\n    return production_engine()",
        fix="Give a distinct fixture variant its own registered name, then request it explicitly from the tests that use it.",
        canonical="Give local fixture variants a distinct registered name",
        config=("rules", "tests.quality_exclude"),
    )
