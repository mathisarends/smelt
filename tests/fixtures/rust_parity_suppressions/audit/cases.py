"""Suppressions that hide findings, and suppressions that hide nothing."""


def used_code(first, second, third):  # smelt: ignore[complexity/excess-positional-parameters] -- legacy signature
    return first, second, third


def used_name(first, second, third):  # smelt: ignore[complexity/excess-positional-parameters] -- legacy
    return first, second, third


def used_prefix(first, second, third):  # smelt: ignore[CPX] -- whole family
    return first, second, third


def lower_case(first, second, third):  # smelt: ignore[cpx003] -- spelled in lower case
    return first, second, third


def partly_unused(first, second, third):  # smelt: ignore[complexity/excess-positional-parameters, complexity/forbidden-nested-conditional] -- one is stale
    return first, second, third


def without_reason(first, second, third):  # smelt: ignore[complexity/excess-positional-parameters]
    return first, second, third


def bare(first, second, third):  # smelt: ignore -- everything on this line
    return first, second, third


def spanning(  # smelt: ignore[complexity/excess-positional-parameters] -- the header spans lines
    first,
    second,
    third,
):
    return first, second, third


def nested(flag, other):
    return 1 if flag else 2 if other else 3  # smelt: ignore[complexity/forbidden-nested-conditional, complexity/excess-positional-parameters] -- nested on purpose


UNUSED = 1  # smelt: ignore[complexity/excess-positional-parameters] -- nothing here
BARE_UNUSED = 2  # smelt: ignore -- nothing here either
EMPTY_REASON = 3  # smelt: ignore[complexity/excess-positional-parameters] --
INACTIVE = 4  # smelt: ignore[typing/forbidden-future-annotations] -- a known rule this run does not enable
TEXT = "# smelt: ignore[complexity/excess-positional-parameters] -- inside a string"
# smelt: ignore[complexity/excess-positional-parameters] -- a comment on its own line
NÄME = "ü"  # smelt: ignore[complexity/excess-positional-parameters] -- non-ASCII before the comment
MIXED = 5  # smelt:ignore[ complexity/excess-positional-parameters ,  complexity/forbidden-nested-conditional ]--tight spacing
