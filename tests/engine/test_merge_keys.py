from __future__ import annotations

import io

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from smelt.engine.merge_keys import expand_merge_keys, restore_merge_keys


def _load(text: str) -> tuple[YAML, CommentedMap]:
    yaml = YAML(typ="rt")
    root = yaml.load(text)
    assert isinstance(root, CommentedMap)
    return yaml, root


def _dump(yaml: YAML, root: object) -> str:
    output = io.StringIO()
    yaml.dump(root, output)
    return output.getvalue()


def test_an_unchanged_document_keeps_its_merge_keys() -> None:
    text = "base: &base {a: 1, b: 2}\nuser:\n  <<: *base\n  b: 3\n"
    yaml, root = _load(text)

    merges = expand_merge_keys(root)
    assert root["user"] == {"b": 3, "a": 1}
    written = restore_merge_keys(root, merges)

    assert written == []
    assert _dump(yaml, root) == text


def test_expanded_keys_can_move_without_changing_the_source() -> None:
    yaml, root = _load("base: &base {a: 1}\nuser: {<<: *base, b: 2}\n")
    merges = expand_merge_keys(root)

    root["base"]["nested"] = {"a": root["base"].pop("a")}
    root["user"]["nested"] = {"a": root["user"].pop("a")}
    restore_merge_keys(root, merges)

    assert _dump(yaml, root) == (
        "base: &base {nested: {a: 1}}\nuser: {<<: *base, b: 2}\n"
    )


def test_a_changed_nested_value_inherits_the_rest_through_a_new_anchor() -> None:
    yaml, root = _load("base: &base {style: {a: 1, b: 2}}\nuser: {<<: *base}\n")
    merges = expand_merge_keys(root)

    root["user"]["style"]["b"] = 3
    restore_merge_keys(root, merges)

    assert _dump(yaml, root) == (
        "base: &base {style: &base_style {a: 1, b: 2}}\n"
        "user: {<<: *base, style: {<<: *base_style, b: 3}}\n"
    )


def test_a_user_without_a_key_of_its_source_is_written_out() -> None:
    yaml, root = _load("base: &base {a: 1, b: 2}\nitems:\n- {<<: *base, c: 3}\n")
    merges = expand_merge_keys(root)

    del root["items"][0]["b"]
    written = restore_merge_keys(root, merges)

    assert written == ["items[0]"]
    assert _dump(yaml, root) == "base: {a: 1, b: 2}\nitems:\n- {c: 3, a: 1}\n"
