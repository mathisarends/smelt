from __future__ import annotations

import pytest

from smelt.analysis.coverage import CoverageIndex, is_governed
from smelt.model import ModuleInfo, ModuleKind


def _entry(path: str, status: str) -> dict[str, object]:
    return {
        "path": path,
        "module": None,
        "status": status,
        "kind": None,
        "feature": None,
        "layer": None,
        "wiring": False,
        "central": False,
        "reason": None,
        "policies": [],
        "source_root": None,
    }


def _index(
    *entries: dict[str, object],
    unexplained: tuple[str, ...] = (),
    errors: tuple[str, ...] = (),
) -> CoverageIndex:
    return CoverageIndex.from_report(
        {
            "inventory": list(entries),
            "scan_roots": ["app"],
            "unexplained_exclusions": list(unexplained),
            "discovery_errors": list(errors),
        }
    )


class TestCoverageIndex:
    def test_only_files_without_a_policy_are_gaps(self) -> None:
        index = _index(
            _entry("app/a.py", "governed"),
            _entry("app/__init__.py", "facade"),
            _entry("app/b.py", "unclassified"),
            _entry("tool.py", "uncovered"),
            _entry("old.py", "excluded"),
            _entry("tests/fakes.py", "test_support"),
        )

        assert [entry.path for entry in index.gaps] == ["app/b.py", "tool.py"]
        assert not index.complete

    def test_a_governed_inventory_is_complete(self) -> None:
        assert _index(_entry("app/a.py", "governed")).complete

    @pytest.mark.parametrize(
        "index",
        [
            _index(unexplained=("old/**",)),
            _index(errors=("cannot read app",)),
        ],
        ids=["unexplained-exclusion", "discovery-error"],
    )
    def test_open_questions_about_the_inventory_keep_it_incomplete(
        self, index: CoverageIndex
    ) -> None:
        assert index.gaps == ()
        assert not index.complete

    def test_summary_counts_every_status(self) -> None:
        summary = _index(
            _entry("app/a.py", "governed"),
            _entry("app/b.py", "governed"),
            _entry("tool.py", "uncovered"),
        ).summary()

        assert summary["counts"] == {
            "governed": 2,
            "facade": 0,
            "unclassified": 0,
            "uncovered": 1,
            "excluded": 0,
            "test_support": 0,
        }


class TestIsGoverned:
    @pytest.mark.parametrize(
        "info",
        [
            ModuleInfo("app.domain.a", ModuleKind.FEATURE, layer="domain"),
            ModuleInfo("app.wiring", ModuleKind.UNCLASSIFIED, wiring=True),
            ModuleInfo("app.shared", ModuleKind.SHARED),
            ModuleInfo("app.main", ModuleKind.COMPOSITION_ROOT),
        ],
        ids=["layer", "wiring", "shared", "composition-root"],
    )
    def test_a_module_with_a_role_is_governed(self, info: ModuleInfo) -> None:
        assert is_governed(info)

    def test_a_feature_module_needs_a_layer_once_layers_are_declared(self) -> None:
        info = ModuleInfo("app.chat.tool", ModuleKind.FEATURE, feature="chat")

        assert is_governed(info, layers_declared=False)
        assert not is_governed(info, layers_declared=True)

    def test_a_module_outside_the_architecture_is_not_governed(self) -> None:
        assert not is_governed(None)
