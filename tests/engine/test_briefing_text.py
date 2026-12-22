from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.targets import resolve_target

if TYPE_CHECKING:
    from smelt.engine.check import CheckOutcome


class TestFeatureText:
    def test_text_matches_architecture(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        briefing = build_briefing(ctx, resolve_target(ctx, "voice"), outcome.report)

        rendered = render_briefing(briefing, ctx)
        assert "Rule: architecture/forbidden-layer-dependency: error" in rendered
        architecture_text = (
            "\n".join(
                line for line in rendered.splitlines() if not line.startswith("Rule:")
            )
            + "\n"
        )
        assert architecture_text == (
            "Feature: voice   (gateway.features.voice)\n"
            "\n"
            "Policy: Layer and feature boundaries apply as configured; wiring and composition roots\n"
            "        have exceptions.\n"
            "Coverage: configured; complete policy assignment for 10 source files.\n"
            "Imports: direct only (indirect chains require architecture.import_graph.transitive: true)\n"
            "\n"
            "Layers:\n"
            "  domain         → (nothing)            third-party: only pydantic\n"
            "  application    → domain               third-party: not fastapi, sqlalchemy, dishka\n"
            "  infrastructure → domain, application  third-party: all allowed\n"
            "  presentation   → application          third-party: all allowed\n"
            "Cross-feature:    only application → application\n"
            "Shared:           gateway.shared (must not import features)\n"
            "Composition root: gateway.bootstrap, gateway.main\n"
            "\n"
            "Tests: no layout enforced\n"
            "\n"
            "Current violations: 5 errors (architecture/composition-root-leak, architecture/cross-feature-import, architecture/forbidden-layer-dependency)\n"
        )


class TestModuleText:
    def test_marks_current_layer(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        target = resolve_target(
            ctx, "src/gateway/features/voice/application/session.py"
        )

        text = render_briefing(build_briefing(ctx, target, outcome.report), ctx)

        assert "Kind: feature voice, layer application\n" in text
        assert " *application    → domain" in text
        assert text.endswith(
            "Current violations: 2 errors (architecture/forbidden-layer-dependency)\n"
        )

    def test_shared_module_kind(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        target = resolve_target(ctx, "src/gateway/shared/clock.py")

        text = render_briefing(build_briefing(ctx, target, outcome.report), ctx)

        assert "Kind: shared (importable by all features" in text
