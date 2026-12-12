"""A rebound isinstance disables idioms/prefer-match-type-dispatch for the whole file."""


def isinstance(value, kind):
    return True


def chain(value):
    if isinstance(value, int):
        pass
    elif isinstance(value, str):
        pass
