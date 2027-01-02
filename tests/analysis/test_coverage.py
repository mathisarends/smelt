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


class TestCoverageIndex:
    @pytest.mark.parametrize("complete", [True, False])
    def test_the_report_decides_whether_an_unclassified_file_is_a_gap(
        self, *, complete: bool
    ) -> None:
        index = CoverageIndex.from_report(
            {
                "inventory": [_entry("app/b.py", "unclassified")],
                "scan_roots": ["app"],
                "unexplained_exclusions": [],
                "discovery_errors": [],
                "complete": complete,
            }
        )

        assert index.complete is complete
        assert index.for_path("app/b.py") is not None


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
