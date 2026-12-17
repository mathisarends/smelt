"""Colors, wrapping and counts shared by the text renderers."""

import textwrap

from smelt.diagnostics.violation import Severity

BOLD = "\x1b[1m"
GREEN = "\x1b[32m"
RED = "\x1b[31m"
YELLOW = "\x1b[33m"

_WIDTH = 88
_RESET = "\x1b[0m"
SEVERITY_COLORS = {
    Severity.ERROR: "\x1b[31m",
    Severity.WARNING: "\x1b[33m",
    Severity.HINT: "\x1b[36m",
}


class TextStyle:
    def __init__(
        self,
        color: bool,
        *,
        concise: bool = False,
        statistics_by: str = "rule",
        verbose: bool = False,
    ) -> None:
        self.statistics_by = statistics_by
        self._color = color
        self.concise = concise
        self.verbose = verbose

    def __call__(self, text: str, *codes: str) -> str:
        if not self._color or not codes:
            return text
        return "".join(codes) + text + _RESET


def wrap(label: str, text: str) -> str:
    return textwrap.fill(
        text,
        width=_WIDTH,
        initial_indent=f"  {label}",
        subsequent_indent=" " * (len(label) + 2),
        break_on_hyphens=False,
        break_long_words=False,
    )


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"
