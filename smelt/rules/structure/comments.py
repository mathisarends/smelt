from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class RedundantComment(Rule):
    name = "layout/redundant-comment"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A comment or docstring only restates the name it documents.",
        rationale=(
            "A comment that repeats the name below it adds reading time and no "
            "information, and it drifts once the code changes. This opt-in hint "
            "compares words, not meaning. It checks the standalone comment block "
            "directly above a def, a class or an assignment to a single name, and "
            "the whole docstring of a module, class or function. Names and comments "
            "are split at punctuation, underscores and CamelCase humps and "
            "lowercased. Articles, prepositions and filler words (a, an, the, of, "
            "for, to, by, with, get, return, returns, this, class, function, method, "
            "helper, module, value, ...) are dropped, and plurals and third-person "
            "verbs are stemmed lightly (users and creates lose their s, entries "
            "becomes entry). The comment is reported when every remaining word is a "
            "word of the name, and never when no word remains. A docstring that "
            "goes on to document arguments, raised exceptions or behavior adds "
            "words and is not reported. Comment blocks with tool directives, "
            "license text, TODO/FIXME markers, section dividers or links are left "
            "alone, as are trailing comments. Paraphrases with synonyms are out of "
            "scope. Commented-out code, untracked TODOs and dividers are Ruff's "
            "ERA001, TD003 and FIX002. Tests are not reported."
        ),
        bad=(
            "# Get user by id\n"
            "def get_user_by_id(user_id: UserId) -> User: ...\n\n"
            "class OrderRepository:\n"
            '    """Repository for orders."""'
        ),
        good=(
            "# Cached because the upstream API is rate limited.\n"
            "def get_user_by_id(user_id: UserId) -> User: ...\n\n"
            "class OrderRepository:\n"
            '    """Orders by customer; archived orders are never returned."""'
        ),
        fix=(
            "Say why the code exists or what is non-obvious about it, or remove the "
            "comment. When layout/module-docstring-convention or "
            "layout/missing-interface-docstring requires the docstring, the "
            "finding says so: write a better docstring instead of removing it. No "
            "source is rewritten. Enable rules: {layout/redundant-comment: hint}, or "
            "select layout/redundant-comment."
        ),
        canonical="Avoid comments and docstrings that only repeat a name",
        config=("rules",),
    )


class ForbiddenComment(Rule):
    activation = POLICIES["layout/forbidden-comment"]
    name = "layout/forbidden-comment"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.ERROR
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        before_edit=True,
        summary="A comment where the package's comments convention forbids it.",
        rationale=(
            "Comments are where code explains or excuses itself. A comment that "
            "justifies a workaround is copied next to the next workaround, and "
            "prose drifts from the code it describes. Smelt cannot judge whether "
            "a comment is relevant, so this rule does not try: under "
            "comments: forbid every comment is a finding unless it is "
            "recognizably not prose. It reads the # comments of analyzed "
            "production modules, tests and test support files. Consecutive comment lines on "
            "lines of their own are one finding; a trailing comment is its own. "
            "Not reported: a comment that starts with a tool directive in that "
            "tool's own syntax, such as noqa: E501, type: ignore[attr-defined], "
            "pyright: ignore, pylint: disable=..., mypy: ignore-errors, pragma: no "
            "cover, fmt: off, isort: skip, nosec or smelt: ignore[...]. Text after "
            "a suppression is its reason, which "
            "meta/missing-tool-suppression-reason and "
            "meta/missing-suppression-reason govern. Any other text beside a "
            "directive is reported: text before it, text after a directive that "
            "suppresses nothing, such as fmt: skip, and a prefix without the "
            "directive's syntax, such as a type comment other than type: ignore. "
            "Also not reported: a shebang or an encoding declaration on the first "
            "two lines, and a license header before the first statement whose "
            "first line starts with Copyright, (c), SPDX- or Licensed under. Links "
            "and issue references get no exception, because a link lets any prose "
            "pass beside it: the reason for a workaround belongs in the commit "
            "message, open work in an issue. Docstrings and other strings are not "
            "comments here. An inline suppression does not hide a finding of this "
            "rule, because it would be a comment excusing the code; exceptions are "
            "scoped ignore entries in smelt.yml. allow exempts a more specific "
            "package."
        ),
        bad=(
            "# The SDK drops the first request after a reconnect, so try twice.\n"
            "for _ in range(2):  # https://github.com/org/sdk/issues/412\n"
            "    response = client.fetch()\n\n"
            "TIMEOUT = 5  # seconds"
        ),
        good=(
            "for _ in range(FETCH_ATTEMPTS_AFTER_RECONNECT):\n"
            "    response = client.fetch()\n\n"
            "TIMEOUT_SECONDS = 5"
        ),
        fix=(
            "Say in code what the comment says: rename or extract so a name states "
            "what the code does, give a value a name or type that carries its "
            "meaning, and pin the reason for a special case in a test named after "
            "it. Record an exception to another rule as a scoped ignore entry in "
            "smelt.yml, open work as an issue, and why the code changed, with any "
            "upstream link, in the commit message. Keep a tool directive alone. No "
            "source is rewritten. Set style.comments: forbid, or the option in a "
            "package override, to enable the rule."
        ),
        canonical="Write no comments; say it in names, types and tests",
        config=("style.comments", "overrides"),
        smell=(
            "Prose in a comment explains or excuses code that could say it "
            "itself, and the excuse is copied to the next workaround."
        ),
        no_smell=(
            "A tool directive in its own syntax, a shebang, an encoding line and a "
            "license header stay; any other exception is a scoped ignore entry in "
            "smelt.yml with its reason."
        ),
        repair=(
            "Move what the comment says into a name, a type, a test, smelt.yml, an "
            "issue or the commit message, and keep a tool directive alone."
        ),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        contract = ctx.contracts.policy_for(target.module, "comments")
        if contract is None or contract.spec.comments != "forbid":
            return None
        return self.doc.canonical
