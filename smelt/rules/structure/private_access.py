from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ForeignPrivateAccess(Rule):
    activation = POLICIES["visibility/foreign-private-access"]
    name = "visibility/foreign-private-access"
    code = name
    category = Category.VISIBILITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary=(
            "Production code uses a private symbol or private attribute owned by "
            "another project module."
        ),
        rationale=(
            "A leading underscore marks a name as private to its owner. Reaching "
            "into a collaborator's private helpers, fields or methods couples the "
            "caller to implementation details. The rule reports an import or read "
            "of a module-level private name from another project module, also "
            "inside the same package. It also reports any access to a private "
            "member, such as self.log._images, when the receiver's project class "
            "is known and lives in another module. A method may use its own and "
            "inherited members. Smelt knows the class from annotations, "
            "constructors and simple aliases, and unlike Ruff SLF001 it does not "
            "report unknown receivers."
        ),
        bad=(
            "# app/client.py\nfrom app.session import SessionLog\n"
            "from .service import _normalize\n"
            "def persist(log: SessionLog):\n"
            "    return _normalize(log._images.retain())"
        ),
        good=(
            "# app/client.py\nfrom app.session import SessionLog\n"
            "from .service import normalize\n"
            "def persist(log: SessionLog):\n"
            "    return normalize(log.retain_images())"
        ),
        fix=(
            "Give a shared helper a module-public name, or move it into the "
            "module that uses it. For attributes, expose a meaningful operation "
            "on the owning class; do not merely rename or wrap internal state to "
            "silence the report. Set private_attribute_boundary under style to "
            "package to allow attribute access between modules of the same "
            "package."
        ),
        canonical=(
            "Use only your own module's private names; expose a public "
            "operation instead"
        ),
        config=(
            "rules",
            "style.private_attribute_boundary",
            "overrides",
            "architecture.import_graph.type_checking",
        ),
    )
