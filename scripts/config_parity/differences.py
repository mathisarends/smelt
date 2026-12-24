import re
from typing import Any

_STRING_BRANCH = ".str:"
_PYTHON_LABELS = re.compile(
    r"\.(?:literal\[[^\]]*\]|function-after\[[^\]]*\]|RuleOverride|SourceExclusion"
    r"|CrossFeatureAllowance|str(?=:))"
)


def has_python_label(message: str) -> bool:
    return _PYTHON_LABELS.search(message) is not None


def labeled_difference(python: str, rust: str) -> str | None:
    expected = {_PYTHON_LABELS.sub("", line) for line in python.splitlines()}
    actual = set(rust.splitlines())
    if extra := actual - expected:
        return f"only rust: {sorted(extra)}"
    locations = {
        _PYTHON_LABELS.sub("", line).split(": ", 1)[0]
        for line in python.splitlines()
        if _STRING_BRANCH not in line
    }
    if missing := locations - {line.split(": ", 1)[0] for line in actual}:
        return f"only python: {sorted(missing)}"
    return None


def first_difference(left: Any, right: Any, path: str = "") -> str | None:
    match left, right:
        case dict(), dict():
            return _mapping_difference(left, right, path)
        case list(), list():
            return _list_difference(left, right, path)
    return None if left == right else f"{path}: python {left!r} / rust {right!r}"


def _mapping_difference(
    left: dict[str, Any], right: dict[str, Any], path: str
) -> str | None:
    for key in left.keys() | right.keys():
        if key not in left or key not in right:
            return f"{path}.{key}: only in {'rust' if key in right else 'python'}"
        found = first_difference(left[key], right[key], f"{path}.{key}")
        if found:
            return found
    return None


def _list_difference(left: list[Any], right: list[Any], path: str) -> str | None:
    if len(left) != len(right):
        return f"{path}: {left!r} != {right!r}"
    for index, (first, second) in enumerate(zip(left, right, strict=True)):
        found = first_difference(first, second, f"{path}[{index}]")
        if found:
            return found
    return None
