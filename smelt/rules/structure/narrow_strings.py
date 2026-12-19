from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class PreferNarrowStringParameter(Rule):
    name = "typing/prefer-narrow-string-parameter"
    code = name
    category = Category.TYPING
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A private method branches on a str parameter that only receives literals.",
        rationale=(
            "_move(self, command: str) accepts every string, so a typo such as "
            "'OPNE' passes the 'STOP' guard and takes the wrong branch without an "
            "error. This opt-in review reports a parameter annotated as str when "
            "the method compares it with a string literal, a collection of them or "
            "a match case, and every call passes it one of at least three distinct "
            "literals. It reads private instance methods without decorators, "
            "including async ones, that their own class calls as self._name(...), "
            "binding positional and keyword arguments alike. The observed calls do "
            "not prove the full contract, so the rule stays quiet when a call "
            "passes a variable, leaves the argument to its default or unpacks *args "
            "or **kwargs, when the method is referenced without a call, from "
            "another class or from another module, when the method is defined "
            "twice, when the parameter is assigned again and when any class in the "
            "project derives from the method's class. Public methods, which accept "
            "open input such as device-defined modes, and tests are not reported."
        ),
        bad=(
            "class Cover:\n"
            "    async def open(self) -> None:\n"
            "        await self._move('OPEN')\n\n"
            "    async def close(self) -> None:\n"
            "        await self._move('CLOSE')\n\n"
            "    async def stop(self) -> None:\n"
            "        await self._move('STOP')\n\n"
            "    async def _move(self, command: str) -> None:\n"
            "        if command == 'STOP':\n"
            "            ..."
        ),
        good=(
            "class CoverCommand(StrEnum):\n"
            "    OPEN = 'OPEN'\n"
            "    CLOSE = 'CLOSE'\n"
            "    STOP = 'STOP'\n\n"
            "class Cover:\n"
            "    async def open(self) -> None:\n"
            "        await self._move(CoverCommand.OPEN)\n\n"
            "    async def _move(self, command: CoverCommand) -> None:\n"
            "        if command is CoverCommand.STOP:\n"
            "            ..."
        ),
        fix=(
            "If the reported values are the supported ones, annotate the parameter "
            "with a Literal of them, or with a StrEnum when other code shares the "
            "values, and update every call in the same change. Keep the serialized "
            "strings: a StrEnum member compares and serializes as its value. Leave "
            "the parameter a str when it accepts open input that the calls only "
            "sample. No automatic rewrite is performed."
        ),
        canonical=(
            "Annotate a str parameter that only takes a fixed set of values with a "
            "Literal or StrEnum"
        ),
        config=("rules", "overrides"),
        smell="A misspelled value type-checks and silently takes the wrong branch.",
        no_smell="Keep str where the values are open input and the calls only sample them.",
        repair="Annotate the parameter with a Literal or StrEnum of the supported values.",
    )
