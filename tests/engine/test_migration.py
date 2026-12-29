from smelt.engine.migration import migrate_policy


def test_a_current_file_with_merge_keys_stays_unchanged() -> None:
    text = """\
version: 5
overrides:
  base: &base {match: app, style: {private_modules: forbid}}
  api: {<<: *base, match: app.api}
"""

    assert migrate_policy(text).text == text
