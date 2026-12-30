from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PrivateTestAccess(Rule):
    scope = "test"
    name = "tests/private-access"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A test imports or reads a private production name through a known module or instance.",
        rationale=(
            "Testing an observable public contract lets internal helpers change "
            "without rewriting tests. The rule reports imports of private "
            "production names, private accesses through a production module and "
            "private reads, calls and patches on an instance of a known "
            "production class. Smelt knows the class from constructors, "
            "annotations, fixtures and helpers in the same file, and follows one "
            "public attribute of the instance. Replacing a private constant with "
            "a literal, such as a shorter timeout, is allowed. Unknown factories "
            "and getattr or setattr are not seen."
        ),
        bad="from app.service import _normalize\ndef test_normalize():\n    assert _normalize('A') == 'a'",
        good="from app.service import normalize\ndef test_normalize():\n    assert normalize('A') == 'a'",
        fix=(
            "Exercise the supported behavior that uses the helper. A patched "
            "private collaborator, such as _connect or _create_client, is a seam: "
            "inject it through the constructor or a parameter and pass a fake. "
            "Keep a reasoned exception for a deliberate implementation test, on "
            "the affected name in a multiline import."
        ),
        canonical=(
            "Test public behavior; do not import or read private production names"
        ),
        config=("rules", "tests.quality_exclude"),
    )
