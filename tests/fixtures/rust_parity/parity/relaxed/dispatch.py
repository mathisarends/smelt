"""The relaxed package requires four branches before idioms/prefer-match-type-dispatch reports."""


def three(value):
    if isinstance(value, int):
        pass
    elif isinstance(value, str):
        pass
    elif isinstance(value, bytes):
        pass


def four(value):
    if isinstance(value, int):
        pass
    elif isinstance(value, str):
        pass
    elif isinstance(value, bytes):
        pass
    elif isinstance(value, list):
        pass
