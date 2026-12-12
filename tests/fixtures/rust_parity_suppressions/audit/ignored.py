"""A configured ignore hides the finding before the suppression sees it."""


def ignored(first, second, third):  # smelt: ignore[complexity/excess-positional-parameters] -- already ignored in smelt.yml
    return first, second, third
