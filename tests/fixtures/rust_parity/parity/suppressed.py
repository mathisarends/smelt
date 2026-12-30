"""Inline suppressions in the positions the tokenizer distinguishes."""

from os import (  # smelt: ignore[complexity/forbidden-nested-conditional] -- covers the whole import statement
    path,
    sep,  # smelt: ignore[complexity/excess-positional-parameters] -- stays on this imported name
)

a = b = c = d = e = 1

hidden = a if b else c if d else e  # smelt: ignore[complexity/forbidden-nested-conditional] -- exact code
by_name = a if b else c if d else e  # smelt: ignore[complexity/forbidden-nested-conditional] -- name
by_prefix = a if b else c if d else e  # smelt: ignore[cpx] -- lowercase prefix
every_code = a if b else c if d else e  # smelt: ignore -- every code
other_code = a if b else c if d else e  # smelt: ignore[complexity/excess-positional-parameters] -- wrong code stays reported
multiline = (
    a if b else c if d else e  # smelt: ignore[complexity/forbidden-nested-conditional] -- interior comment covers the statement
)
after_statement = (
    a if b else c if d else e
)  # smelt: ignore[complexity/forbidden-nested-conditional] -- trailing comment covers the statement
text = "# smelt: ignore[complexity/forbidden-nested-conditional]" if a else "b" if b else "c"


def hidden_function(a, b, c):  # smelt: ignore[complexity/excess-positional-parameters] -- on the definition
    return a, b, c


def spanning_signature(  # smelt: ignore[complexity/excess-positional-parameters] -- first line of the signature
    a,
    b,
    c,
):
    return a, b, c


def closing_comment(
    a,
    b,
    c,
):  # smelt: ignore[complexity/excess-positional-parameters] -- closing line of the signature
    return a, b, c


@print  # smelt: ignore[complexity/excess-positional-parameters] -- decorator lines are separate statements
def below_decorator(a, b, c):
    return a, b, c


# smelt: ignore[complexity/excess-positional-parameters] -- a comment above covers the next statement
def covered_from_above(a, b, c):
    return a, b, c
