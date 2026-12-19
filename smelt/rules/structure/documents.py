from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ExcessDocumentWords(Rule):
    name = "docs/excess-document-words"
    code = name
    category = Category.DOCS
    scope = "project"
    activation = POLICIES["docs/excess-document-words"]
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A document exceeds the word budget set for its path.",
        rationale=(
            "A short entry point lets readers find the guidance they need. Set a limit "
            "for each kind of document in docs.budgets. Paths are relative to the project "
            "root. * matches within a path segment and **/ matches zero or more directories. "
            "The lowest matching limit applies once per file. Smelt counts whitespace-separated "
            "words in the file itself, including examples and front matter. It does not follow "
            "links or @imports. Use docs/excess-instruction-words to budget imported instructions "
            "separately. Changed checks and debt track each started block of 50 excess words."
        ),
        bad='docs:\n  budgets:\n    "**/SKILL.md": 500\n# smelt/skills/smelt/SKILL.md contains 1,643 words.',
        good='docs:\n  budgets:\n    "**/SKILL.md": 500\n# The skill has 348 words and links to the rule catalog.',
        fix="Remove repeated guidance and move detailed examples into a linked reference. Keep decisions specific to the project.",
        canonical="Keep each document within the word budget for its path",
        config=("docs.budgets", "project.exclude", "ignore"),
        example_language="yaml",
        smell="A short guide has grown past its configured limit.",
        no_smell="Documents with no matching budget or at the limit pass.",
        repair="Cut repeated text or link to a focused reference.",
    )
