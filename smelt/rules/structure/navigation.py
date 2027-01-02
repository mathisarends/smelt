from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class DeepObjectNavigation(Rule):
    activation = POLICIES["complexity/excess-attribute-depth"]
    name = "complexity/excess-attribute-depth"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Review a method call reached through multiple instance attributes.",
        rationale=(
            "An instance method that reaches through several stored collaborators "
            "depends on their internal arrangement. The rule reports calls with "
            "at least two consecutive attribute accesses from the instance before "
            "the first method call, such as self.browser.input.motor(). Calls on "
            "a direct collaborator, pure data reads, calls on a field a project "
            "class annotates as a read-only value such as str, Path or SecretStr, and "
            "paths through known modules, namespaces, settings or record types "
            "are excluded. Smelt "
            "takes the types from annotations, constructor assignments and "
            "project base classes; declare SDK types it cannot know under "
            "rules.complexity/excess-attribute-depth. An intentional namespace can be a valid "
            "conclusion."
        ),
        bad="class Controller:\n    def aim(self, width, height):\n        return self.browser.input.motor().aim(width, height)",
        good="class Controller:\n    def __init__(self, motor):\n        self.motor = motor\n\n    def aim(self, width, height):\n        return self.motor.aim(width, height)",
        fix=(
            "Receive the needed collaborator directly or ask the direct "
            "collaborator to perform the operation. A local variable alone does "
            "not reduce the coupling. Keep intentional API navigation with a "
            "package override or a reasoned suppression."
        ),
        canonical=(
            "Call methods on direct collaborators, not through chains of "
            "instance attributes"
        ),
        config=("rules", "rules.complexity/excess-attribute-depth", "overrides"),
        smell="A method reaches through one stored collaborator into another, so it depends on how they are wired.",
        no_smell="Navigating the namespaces of an SDK client, or reading values from a settings or record object. Declare such types once under rules.complexity/excess-attribute-depth (namespace_types, instance_factories) instead of suppressing each call.",
        repair="Inject the collaborator the method needs, or ask the direct collaborator to perform the operation; a local variable alone changes nothing.",
        group_by=(
            "namespace_evidence.unresolved_type",
            "namespace_evidence.unresolved_path",
        ),
        subject="{callable}",
    )
