"""Find the suppressions that YAML ignore entries and inline directives declare."""

from __future__ import annotations

import io
import re
import tokenize
from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from smelt.analysis.context import AnalysisContext


_DIRECTIVE = re.compile(
    r"#\s*smelt:\s*(ignore-file|ignore-next|ignore)\b(?:\[([^\]]*)\])?(?:\s*--\s*(.*))?"
)


@dataclass(frozen=True, slots=True)
class ExceptionSite:
    location: str
    selector: str
    reason: str
    inline: bool = False
    problem: str = ""


def exception_sites(ctx: AnalysisContext) -> Iterator[ExceptionSite]:
    members = ctx.config.members
    # The loader appends each member's entries to those of the root.
    own = len(ctx.config.ignore) - sum(len(m.ignore) for m in members.values())
    declared = {"": ctx.config.ignore[:own]} | {
        f"members.{path}.": member.ignore for path, member in members.items()
    }
    for owner, entries in declared.items():
        for index, entry in enumerate(entries):
            location = f"{owner}ignore[{index}].rule"
            yield ExceptionSite(location, entry.rule, entry.reason)
    for path in sorted(ctx.files.all_python_paths()):
        source = ctx.files.read_text(path)
        if "smelt:" not in source:
            continue
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type != tokenize.COMMENT:
                    continue
                match = _DIRECTIVE.search(token.string)
                if match is not None:
                    location = f"{path}:{token.start[0]}"
                    yield from _inline_exceptions(location, match)
        except (tokenize.TokenError, SyntaxError) as error:
            raise AnalysisError(
                f"cannot inspect inline exceptions in {path}: {error}"
            ) from error


def _inline_exceptions(location: str, match: re.Match[str]) -> Iterator[ExceptionSite]:
    kind, selectors, reason = match.groups("")
    names = [name.strip() for name in selectors.split(",") if name.strip()]
    problem = ""
    if kind == "ignore-file":
        problem = "move the file exception to a reasoned YAML ignore entry"
    elif len(names) != 1:
        problem = (
            "name one full rule and give a reason, or use a scoped YAML ignore entry"
        )
    elif not reason.strip():
        problem = "add a reason after --"
    yield ExceptionSite(
        location, selectors.strip(), reason.strip(), inline=True, problem=problem
    )
