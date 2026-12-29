from smelt.engine.migration import split_rules


def test_a_current_file_with_merge_keys_stays_unchanged() -> None:
    text = """\
version: 5
overrides:
  base: &base {match: app, style: {private_modules: forbid}}
  api: {<<: *base, match: app.api}
"""

    assert split_rules(text).text == text
