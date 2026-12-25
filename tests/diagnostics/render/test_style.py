from __future__ import annotations

from smelt.diagnostics.render.style import BOLD, RED, TextStyle, plural, wrap


class TestTextStyle:
    def test_color_wraps_text_in_codes_and_a_reset(self) -> None:
        style = TextStyle(color=True)

        assert style("x", BOLD, RED) == "\x1b[1m\x1b[31mx\x1b[0m"

    def test_plain_style_leaves_text_unchanged(self) -> None:
        assert TextStyle(color=False)("x", BOLD) == "x"

    def test_no_codes_leave_text_unchanged(self) -> None:
        assert TextStyle(color=True)("x") == "x"


class TestWrap:
    def test_continuation_lines_align_after_the_label(self) -> None:
        out = wrap("Repair: ", " ".join(["word"] * 30))

        first, second = out.splitlines()[:2]
        assert first.startswith("  Repair: word")
        assert second.startswith(" " * 10 + "word")
        assert max(len(line) for line in out.splitlines()) <= 88

    def test_long_names_are_not_broken(self) -> None:
        name = "a.very.long.module.path-with-hyphens" * 3

        assert name in wrap("Chain: ", name)


class TestPlural:
    def test_one_keeps_the_singular(self) -> None:
        assert plural(1, "error") == "1 error"

    def test_other_counts_add_an_s(self) -> None:
        assert plural(0, "error") == "0 errors"
        assert plural(2, "error") == "2 errors"
