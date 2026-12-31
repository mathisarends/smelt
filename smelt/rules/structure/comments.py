from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class RedundantComment(Rule):
    name = "layout/redundant-comment"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A comment or docstring only restates the name it documents.",
        rationale=(
            "A comment that repeats the name below it adds reading time and no "
            "information, and it drifts once the code changes. The rule compares "
            "words, not meaning. It reports a comment block directly above a "
            "definition or assignment, or a docstring, when every word except "
            "articles, prepositions and filler words also occurs in the name. "
            "Tool directives, license text, TODO markers and links are left "
            "alone, and tests are not checked. Paraphrases with synonyms are not "
            "recognized."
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
            "Say why the code exists or what is non-obvious about it, or remove "
            "the comment. When layout/module-docstring-convention requires the "
            "docstring, the finding says so: write a better docstring instead of "
            "removing it."
        ),
        canonical="Avoid comments and docstrings that only repeat a name",
        config=("rules",),
    )


class ForbiddenComment(Rule):
    activation = POLICIES["layout/forbidden-comment"]
    name = "layout/forbidden-comment"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        before_edit=True,
        summary="A comment where the package's comments convention forbids it.",
        rationale=(
            "A comment that justifies a workaround is copied next to the next "
            "workaround, and prose drifts from the code it describes. Smelt "
            "cannot judge whether a comment is relevant, so with the rule "
            "enabled every comment in production modules, tests and test support "
            "files is a finding. Tool directives in their own syntax with the "
            "reason of a suppression, a shebang, an encoding line and a license "
            "header stay. Links and issue references get no exception. An inline "
            "suppression does not hide the finding; use an ignore entry in "
            "smelt.yml."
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
            "Rename or extract so a name states what the code does, and pin the "
            "reason for a special case in a test named after it. Record an "
            "exception to another rule as an ignore entry in smelt.yml, open work "
            "as an issue, and why the code changed in the commit message."
        ),
        canonical="Write no comments; say it in names, types and tests",
        config=("rules.layout/forbidden-comment", "overrides"),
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
