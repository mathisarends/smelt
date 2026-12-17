from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config.source import SourceStore

if TYPE_CHECKING:
    from pathlib import Path


class _EmptyView(SourceStore):
    """A view that holds none of the files on disk, as a Git index may."""

    def read_bytes(self, path: Path) -> bytes:
        raise FileNotFoundError(path)


def test_text_has_the_same_newlines_on_every_platform(tmp_path: Path) -> None:
    source = tmp_path / "a.py"
    source.write_bytes(b"A = 1\r\nB = 2\rC = 3\n")

    assert SourceStore().read_text(source) == "A = 1\nB = 2\nC = 3\n"


def test_text_is_decoded_strictly_in_the_requested_encoding(tmp_path: Path) -> None:
    source = tmp_path / "a.py"
    source.write_bytes(b"NAME = '\xfc'\n")

    with pytest.raises(UnicodeDecodeError):
        SourceStore().read_text(source)
    assert SourceStore().read_text(source, encoding="latin-1") == "NAME = 'ü'\n"


def test_bases_of_installed_packages_are_read_from_disk(tmp_path: Path) -> None:
    base = tmp_path / "base.yml"
    base.write_text("version: 3\n", encoding="utf-8")
    view = _EmptyView()

    with pytest.raises(FileNotFoundError):
        view.read_text(base)
    assert view.installed().read_text(base) == "version: 3\n"
