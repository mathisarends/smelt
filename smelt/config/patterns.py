import posixpath
import re
from collections.abc import Collection, Iterator
from functools import cache

DOTTED_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")


def module_prefixes(module: str) -> Iterator[str]:
    while module:
        yield module
        module = module.rpartition(".")[0]


@cache
def _path_regex(pattern: str) -> re.Pattern[str]:
    parts: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            parts.append(".*")
            i += 2
        elif pattern[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(parts) + "(?:/.*)?")


def path_matches(pattern: str, path: str) -> bool:
    return _path_regex(pattern.strip("/")).fullmatch(path) is not None


@cache
def _module_regex(pattern: str) -> re.Pattern[str]:
    parts: list[str] = []
    for index, segment in enumerate(pattern.split(".")):
        if segment == "**":
            parts.append(r"(?:\.[^.]+)*" if index else r"[^.]+(?:\.[^.]+)*")
            continue
        piece = re.escape(segment).replace(r"\*", "[^.]*")
        parts.append(rf"\.{piece}" if index else piece)
    return re.compile("".join(parts))


def module_matches(pattern: str, module: str) -> bool:
    return _module_regex(pattern).fullmatch(module) is not None


def selects(consumer: str, module: str) -> bool:
    package = consumer.removesuffix(".**")
    return module == package or module.startswith(f"{package}.")


def check_consumers(consumers: Collection[str]) -> None:
    for consumer in consumers:
        if not DOTTED_NAME.match(consumer.removesuffix(".**")):
            msg = (
                f'consumer "{consumer}" is not a dotted module name; name a module '
                "such as app.orders, which also covers its submodules"
            )
            raise ValueError(msg)


def document_glob(raw: str) -> str:
    glob = raw.strip().replace("\\", "/")
    pattern = posixpath.normpath(glob)
    if pattern == "." or escapes_root(glob) or glob.endswith("/"):
        raise ValueError(
            "document globs must be project-relative file paths without '..'"
        )
    file = pattern.removeprefix("{member}/")
    if any(char in file for char in "[]{}"):
        raise ValueError(
            f'document glob "{raw}" supports only *, **, **/ and ? and an optional {{member}}/ prefix'
        )
    return pattern


def escapes_root(path: str) -> bool:
    return (
        path.startswith("/")
        or re.match(r"^[A-Za-z]:", path) is not None
        or ".." in path.split("/")
    )


def is_dotted(value: object) -> bool:
    return isinstance(value, str) and DOTTED_NAME.fullmatch(value) is not None


def check_dotted[T: Collection[str]](values: T) -> T:
    for value in values:
        if not DOTTED_NAME.match(value):
            msg = f'"{value}" is not a dotted module name'
            raise ValueError(msg)
    return values
