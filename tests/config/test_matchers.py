import pytest

from smelt.config import calls, references
from smelt.config.matchers import SourceMatcher


@pytest.fixture(params=["call", "reference"])
def matcher(request: pytest.FixtureRequest) -> SourceMatcher:
    matchers = {
        "call": calls.to("os.environ.get"),
        "reference": references.to("os.environ.get"),
    }
    return matchers[request.param]


def test_exclusions_accumulate_and_keep_the_layer(matcher: SourceMatcher) -> None:
    scoped = matcher.in_layer("domain").outside("app.settings").outside("app.cli")

    assert scoped.layer == "domain"
    assert scoped.excluded_modules == ("app.settings", "app.cli")


def test_scoping_keeps_the_kind_of_matcher(matcher: SourceMatcher) -> None:
    scoped = matcher.outside("app.settings")

    assert type(scoped) is type(matcher)
    assert scoped.kind == matcher.kind


def test_an_exclusion_names_at_least_one_module(matcher: SourceMatcher) -> None:
    with pytest.raises(ValueError, match="at least one qualified module name"):
        matcher.outside()
