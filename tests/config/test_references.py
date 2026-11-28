import pytest

from smelt.config import references


def test_reference_restrictions_are_immutable_and_accumulate() -> None:
    matcher = references.to("os.environ").in_layer("domain")
    scoped = matcher.outside("app.settings").outside("app.bootstrap")
    assert (scoped.kind, scoped.target, scoped.layer) == (
        "reference",
        "os.environ",
        "domain",
    )
    assert scoped.excluded_modules == ("app.settings", "app.bootstrap")
    assert matcher.excluded_modules == ()


def test_reference_matcher_rejects_unqualified_target() -> None:
    with pytest.raises(ValueError, match="qualified reference target"):
        references.to("environ")
