from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import pytest
from ruamel.yaml.comments import CommentedMap

from smelt.config.errors import ConfigError
from smelt.engine.policy_document import (
    OriginalPolicy,
    append_entry,
    child_mapping,
    load_policy,
    move_entry,
    write_migration,
)

if TYPE_CHECKING:
    from collections.abc import Callable


def _write(text: str, change: Callable[[CommentedMap], None]) -> str:
    yaml, root = load_policy(text)
    original = OriginalPolicy(text, deepcopy(root))
    change(root)
    return write_migration(yaml, root, original, notes=[]).text


class TestLoadPolicy:
    def test_an_empty_file_is_an_empty_mapping(self) -> None:
        _, root = load_policy("")

        assert root == CommentedMap()

    def test_a_list_is_not_a_policy(self) -> None:
        with pytest.raises(ConfigError, match="expected a YAML mapping"):
            load_policy("- a\n")

    def test_invalid_yaml_is_a_configuration_error(self) -> None:
        with pytest.raises(ConfigError):
            load_policy("rules: [\n")


class TestWriteMigration:
    def test_an_unchanged_tree_keeps_the_original_text(self) -> None:
        text = "rules:   {a: error}   # odd spacing\n"

        assert _write(text, lambda root: None) == text

    def test_a_changed_tree_keeps_comments(self) -> None:
        text = "rules:\n  a: error  # keep\n"

        def change(root: CommentedMap) -> None:
            root["rules"]["b"] = "hint"

        assert _write(text, change) == "rules:\n  a: error  # keep\n  b: hint\n"


class TestAppendEntry:
    def test_the_blank_line_closing_the_mapping_moves_after_the_new_entry(
        self,
    ) -> None:
        text = "rules:\n  a: error\n\nproject: {}\n"

        def change(root: CommentedMap) -> None:
            append_entry(root["rules"], "b", "hint")

        assert _write(text, change) == "rules:\n  a: error\n  b: hint\n\nproject: {}\n"

    def test_an_inline_comment_stays_with_its_entry(self) -> None:
        text = "rules:\n  a: error  # keep\n\nproject: {}\n"

        def change(root: CommentedMap) -> None:
            append_entry(root["rules"], "b", "hint")

        assert _write(text, change) == (
            "rules:\n  a: error  # keep\n  b: hint\n\nproject: {}\n"
        )


class TestChildMapping:
    def test_a_missing_child_is_created(self) -> None:
        parent = CommentedMap()

        child = child_mapping(parent, "rules")

        assert parent["rules"] is child

    def test_a_scalar_child_needs_manual_migration(self) -> None:
        with pytest.raises(ConfigError, match="migrate this section manually"):
            child_mapping(CommentedMap(rules="error"), "rules")


class TestMoveEntry:
    def test_a_renamed_entry_keeps_its_position_and_comment(self) -> None:
        text = "a: 1\nold: 2  # keep\nc: 3\n"

        def change(root: CommentedMap) -> None:
            move_entry(root, "old", root, new="new")

        assert _write(text, change) == "a: 1\nnew: 2  # keep\nc: 3\n"

    def test_an_entry_moves_to_the_end_of_another_mapping(self) -> None:
        _, root = load_policy("style: {old: 2}\nrules: {a: 1}\n")

        move_entry(root["style"], "old", root["rules"], new="new")

        assert list(root["rules"].items()) == [("a", 1), ("new", 2)]
        assert "old" not in root["style"]

    def test_a_missing_entry_is_left_alone(self) -> None:
        _, root = load_policy("a: 1\n")

        move_entry(root, "old", root, new="new")

        assert dict(root) == {"a": 1}

    def test_an_existing_destination_needs_reconciliation(self) -> None:
        _, root = load_policy("old: 1\nnew: 2\n")

        with pytest.raises(ConfigError, match="reconcile the entries manually"):
            move_entry(root, "old", root, new="new")
