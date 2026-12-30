from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ForbiddenDirectory(Rule):
    name = "layout/forbidden-directory"
    code = name
    category = Category.LAYOUT
    scope = "project"
    activation = POLICIES["layout/forbidden-directory"]
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A directory has a name the project does not allow.",
        rationale=(
            "Some projects do without certain directories, such as misc or "
            "examples. List their names in project.forbidden_directories. A name "
            "matches whole directory names at any depth below the project root, "
            "with the same capitalization. Files of every type count, also outside "
            "the source and test roots. A directory without files is not reported. "
            "Nested matches give one finding for the outermost directory. Files "
            "such as examples.py are not affected. Paths under project.exclude and "
            "tool/cache directories are skipped."
        ),
        bad="# With project.forbidden_directories: [misc]\napp/misc/dates.py",
        good="# With project.forbidden_directories: [misc]\napp/dates.py",
        fix=(
            "Move the files to a directory the project allows and update "
            "references, or delete them. Use a reasoned ignore.paths entry for a directory that an "
            "external tool requires."
        ),
        canonical="Do not create a directory the project forbids",
        config=("project.forbidden_directories", "project.exclude", "ignore"),
        example_language="text",
    )
