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
            "separately. Changed checks and debt track each started block of 50 excess words. "
            "An unchanged copy of the bundled skill at .agents/skills/smelt/SKILL.md is exempt."
        ),
        bad='docs:\n  budgets:\n    "**/SKILL.md": 500\n# A 1,600-word skill repeats the rule catalog.',
        good='docs:\n  budgets:\n    "**/SKILL.md": 500\n# A 100-word skill points agents to smelt rules.',
        fix="Cut repetition and obsolete examples first. Link to a focused reference when readers need the detail.",
        canonical="Keep each document within the word budget for its path",
        config=("docs.budgets", "project.exclude", "ignore"),
        example_language="yaml",
        smell="A short guide has grown past its configured limit.",
        no_smell="Documents with no matching budget or at the limit pass.",
        repair="Cut repetition first. Link to an existing reference for detail.",
    )


class MissingDocumentBudget(Rule):
    name = "docs/missing-document-budget"
    code = name
    category = Category.DOCS
    scope = "project"
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A Markdown file has no matching word budget.",
        rationale=(
            "A new page can escape every per-file limit. Enable this rule explicitly "
            "to require coverage of all .md files or just those matching docs.markdown. "
            "The presence of docs.budgets alone leaves this check off. "
            "Any matching budget covers the file, including a zero-word budget. "
            "An unchanged copy of the bundled skill at .agents/skills/smelt/SKILL.md needs no budget."
        ),
        bad='docs:\n  budgets: {"docs/0*.md": 800}\n# docs/20-routers.md has no budget.',
        good='docs:\n  budgets: {"docs/**/*.md": 1500, "docs/0*.md": 800}',
        fix="Add a limit in docs.budgets. For a deliberately unlimited file, record a reason in ignore for this rule.",
        canonical="Give each Markdown page in scope a matching docs.budgets entry",
        config=("docs.markdown", "docs.budgets", "project.exclude", "ignore"),
        example_language="yaml",
        smell="A new guide falls outside all configured budgets.",
        no_smell="A matching budget covers the file even when a stricter one also matches.",
        repair="Add a matching limit or explain why this file should stay unlimited.",
        before_edit=True,
    )


class ExcessParagraphWords(Rule):
    name = "docs/excess-paragraph-words"
    code = name
    category = Category.DOCS
    scope = "project"
    activation = POLICIES["docs/excess-paragraph-words"]
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A Markdown paragraph exceeds the configured word limit.",
        rationale=(
            "A short page can still bury an instruction in a long paragraph. "
            "Set max to check paragraphs in all .md files or the subset selected by "
            "docs.markdown, independently of file budgets. Wrapped lines belong to "
            "one paragraph. Each paragraph in a list or quote counts once. "
            "Count whitespace-separated text including inline code and link labels. "
            "Skip headings, tables, fenced and indented code blocks, front matter "
            "and raw HTML blocks. The limit measures length only."
        ),
        bad="With a six-word limit, this sentence exceeds the budget.",
        good="Keep paragraphs within six words.",
        fix="Cut repetition. Use a list for steps, a table for comparisons or an example for a complex condition.",
        canonical="Keep Markdown paragraphs within the configured word limit",
        config=("rules", "docs.markdown", "project.exclude", "ignore"),
        example_language="markdown",
        smell="A paragraph or list item exceeds max.",
        no_smell="A paragraph at the limit passes, even across several lines.",
        repair="Shorten the text or turn related facts into a list, table or example.",
        before_edit=True,
    )
