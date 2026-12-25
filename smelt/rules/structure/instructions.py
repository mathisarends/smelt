from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ExcessInstructionWords(Rule):
    name = "docs/excess-instruction-words"
    code = name
    category = Category.DOCS
    scope = "project"
    activation = POLICIES["docs/excess-instruction-words"]
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="An agent instruction file loads more words at session start than the budget allows.",
        rationale=(
            "Agents load these files into every session and rarely delete from them, "
            "so each line costs context and competes with the task. Every AGENTS.md "
            "and CLAUDE.md below the project root is measured on its own, together "
            "with the Markdown files it imports with @path, up to four levels deep. "
            "Imports in code spans and code blocks do not count. Debt and changed "
            "checks accept the current size of a file over the budget and report it "
            "again for every 50 words it gains."
        ),
        bad="# rules: {docs/excess-instruction-words: {max: 500}}\n# AGENTS.md: 2,268 words that restate the policy and the history of past changes",
        good="# AGENTS.md: 300 words that point to `smelt check --changed` and keep the instructions that need judgment",
        fix="Delete what a check, the code or smelt context already says, and descriptions of past changes. Turn a correction you repeat into a check. Move instructions for one part of the project into an instruction file in that directory.",
        canonical="Keep agent instruction files within the word budget",
        config=("rules", "project.exclude", "ignore"),
        example_language="text",
        smell="Instructions a check already enforces dilute the ones that need judgment.",
        no_smell="Instructions that all need judgment justify a higher max; exclude a generated instruction file with a reasoned project.exclude entry.",
        repair="Delete restated policy and history until the file fits the budget.",
    )
