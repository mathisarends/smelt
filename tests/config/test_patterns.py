import pytest

from smelt.config.patterns import (
    check_dotted,
    module_matches,
    module_prefixes,
    path_matches,
)


def test_prefixes_run_from_the_module_to_its_root() -> None:
    assert list(module_prefixes("app.chat.domain")) == [
        "app.chat.domain",
        "app.chat",
        "app",
    ]


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        ("app", "app/domain/order.py"),
        ("app/*/order.py", "app/domain/order.py"),
        ("**/order.py", "order.py"),
        ("app/**/order.py", "app/a/b/order.py"),
        ("app/orde?.py", "app/order.py"),
        ("/app/", "app/order.py"),
    ],
)
def test_a_path_glob_covers(pattern: str, path: str) -> None:
    assert path_matches(pattern, path)


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        ("app", "apps/order.py"),
        ("app/*.py", "app/domain/order.py"),
        ("app/orde?.py", "app/orde/.py"),
        ("app.py", "appXpy"),
    ],
)
def test_a_path_glob_does_not_cover(pattern: str, path: str) -> None:
    assert not path_matches(pattern, path)


@pytest.mark.parametrize(
    ("pattern", "module"),
    [
        ("app.*.domain", "app.chat.domain"),
        ("app.**", "app"),
        ("app.**", "app.chat.domain"),
        ("**.domain", "app.chat.domain"),
        ("app.test_*", "app.test_chat"),
    ],
)
def test_a_module_pattern_covers(pattern: str, module: str) -> None:
    assert module_matches(pattern, module)


@pytest.mark.parametrize(
    ("pattern", "module"),
    [
        ("app", "app.chat"),
        ("app.*", "app"),
        ("app.*", "app.chat.domain"),
        ("app.**", "application"),
    ],
)
def test_a_module_pattern_does_not_cover(pattern: str, module: str) -> None:
    assert not module_matches(pattern, module)


@pytest.mark.parametrize("value", ["", "app/chat", "app.", "app.1st", "app.*"])
def test_rejects_what_is_not_a_dotted_module_name(value: str) -> None:
    with pytest.raises(ValueError, match="is not a dotted module name"):
        check_dotted(["app.chat", value])
