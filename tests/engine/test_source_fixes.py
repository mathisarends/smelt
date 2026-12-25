from pathlib import Path

import pytest

from smelt.analysis.errors import AnalysisError
from smelt.engine.source_fixes import SourceEdit
from tests.helpers import check, write_project


def test_edit_reaches_files_below_a_test_root(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n",
            "app/service.py": "value = 1\n",
            "tests/test_service.py": "expected = 1\n",
        },
    )
    outcome = check(root)
    edit = SourceEdit.prepare(
        outcome.context, "tests/test_service.py", lambda text: text.replace("1", "2")
    )
    edit.write(root)
    assert (root / "tests/test_service.py").read_text() == "expected = 2\n"


def test_edit_between_preparation_and_write_is_preserved(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/service.py": "value = 1\n",
        },
    )
    outcome = check(root)
    edit = SourceEdit.prepare(
        outcome.context, "app/service.py", lambda text: text.replace("1", "2")
    )
    target = root / "app/service.py"
    target.write_text("value = 3\n")
    with pytest.raises(AnalysisError, match="changed since fix preparation"):
        edit.write(root)
    assert target.read_text() == "value = 3\n"
