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
            "project root. README.md permits the root file. With project.workspace: uv, "
            "{member}/README.md permits one directly inside each declared, included member. "
            "It matches nothing outside a workspace. **/README.md permits one in any directory. "
            "The check compares paths and never reads the file. It skips "
            "files Git ignores, virtual environments, tool caches and paths in "
            "project.exclude. docs.markdown does not narrow it. A project adds its own pages "
            "to an inherited list with {extend: [...]}."
        ),
        bad="docs:\n  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/guides/*.md]\n# IMPLEMENTATION_SUMMARY.md retells the last change.",
        good="docs:\n  allow: [README.md, AGENTS.md, CHANGELOG.md, docs/guides/*.md]\n# docs/guides/streaming.md shows how to stream a response.",
        fix="Check runtime use and links before removing a file. Move lasting guidance into a permitted page. For a required file such as a prompt the application loads, extend docs.allow with its exact path.",
        canonical="Do not create this Markdown file; docs.allow does not permit its path",
        config=("docs.allow", "project.exclude", "ignore"),
        example_language="yaml",
        smell="IMPLEMENTATION_SUMMARY.md appears beside the README after a change.",
        no_smell="Files that match docs.allow, and documents in other formats.",
        repair="Check runtime use and links. Keep required files explicitly and fold useful notes into a permitted page.",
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
