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
            "for each kind of document in docs.prose_budgets. Paths are relative to the project "
            "root. * matches within a path segment and **/ matches zero or more directories. "
            "The lowest matching limit applies once per file. Smelt counts whitespace-separated "
            "words in the file itself, including headings and front matter. Code blocks in "
            ".md files do not count, so examples stay free. A table counts the words in its "
            "cells. It does not follow "
            "links or @imports. Use docs/excess-instruction-words to budget imported instructions "
            "separately. Changed checks track each started block of 50 excess words. "
            "An unchanged copy of the bundled skill at .agents/skills/smelt/SKILL.md is exempt."
        ),
        bad='docs:\n  prose_budgets:\n    "**/SKILL.md": 500\n# A 1,600-word skill repeats the rule catalog.',
        good='docs:\n  prose_budgets:\n    "**/SKILL.md": 500\n# A 100-word skill points agents to smelt rules.',
        fix="Cut repetition first and keep the examples. Link to a focused reference when readers need the detail.",
        canonical="Keep each document within the word budget for its path",
        config=("docs.prose_budgets", "project.exclude", "ignore"),
        example_language="yaml",
        smell="A short guide has grown past its configured limit.",
        no_smell="Documents with no matching budget or at the limit pass.",
        repair="Cut repetition first. Link to an existing reference for detail.",
    )


class ForbiddenDocument(Rule):
    name = "docs/forbidden-document"
    code = name
    category = Category.DOCS
    scope = "project"
    activation = POLICIES["docs/forbidden-document"]
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A Markdown file is not on the project's list of permitted documents.",
        rationale=(
            "Agents leave summaries, plans and reports next to the code. Nobody maintains "
            "them, and the next agent reads them as current. List the documents the project "
            "keeps in docs.allow; every other .md file is a finding. Paths are relative to the "
            "project root, so README.md permits only the root file and **/README.md permits one "
            "in each directory. The check compares paths and never reads the file. It skips "
            "files Git ignores, virtual environments, tool caches and paths in "
            "project.exclude. docs.markdown does not narrow it. A project adds its own pages "
            "to an inherited list with {extend: [...]}."
        ),
        bad="docs:\n  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/guides/*.md]\n# IMPLEMENTATION_SUMMARY.md retells the last change.",
        good="docs:\n  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/guides/*.md]\n# docs/guides/streaming.md shows how to stream a response.",
        fix="Delete the file. Move what readers still need into a permitted document, and history into the commit or pull request. Extend docs.allow only for a kind of document the project wants permanently.",
        canonical="Do not create this Markdown file; docs.allow does not permit its path",
        config=("docs.allow", "project.exclude", "ignore"),
        example_language="yaml",
        smell="IMPLEMENTATION_SUMMARY.md appears beside the README after a change.",
        no_smell="Files that match docs.allow, and documents in other formats.",
        repair="Delete the file or move its lasting content into a permitted document.",
        before_edit=True,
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
            "The presence of docs.prose_budgets alone leaves this check off. "
            "Any matching budget covers the file, including a zero-word budget. "
            "An unchanged copy of the bundled skill at .agents/skills/smelt/SKILL.md needs no budget."
        ),
        bad='docs:\n  prose_budgets: {"docs/0*.md": 800}\n# docs/20-routers.md has no budget.',
        good='docs:\n  prose_budgets: {"docs/**/*.md": 1500, "docs/0*.md": 800}',
        fix="Add a limit in docs.prose_budgets. For a deliberately unlimited file, record a reason in ignore for this rule.",
        canonical="Give each Markdown page in scope a matching docs.prose_budgets entry",
        config=("docs.markdown", "docs.prose_budgets", "project.exclude", "ignore"),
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
