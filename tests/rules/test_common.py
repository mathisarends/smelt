import pytest

from smelt.rules.common import readable_list


@pytest.mark.parametrize(
    ("items", "text"),
    [([], ""), (["a"], "a"), (["a", "b"], "a and b"), (["a", "b", "c"], "a, b and c")],
)
def test_names_are_joined_for_prose(items: list[str], text: str) -> None:
    assert readable_list(items) == text


def test_the_conjunction_can_offer_a_choice() -> None:
    assert readable_list(["a", "b", "c"], conjunction="or") == "a, b or c"
