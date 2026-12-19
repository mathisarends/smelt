def build():
    return _LIMIT, _STATE


register(build)
_LIMIT = 3


def reset():
    global _STATE
    _STATE = 1


_STATE = 0
