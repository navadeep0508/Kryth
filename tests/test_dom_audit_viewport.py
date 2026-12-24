"""Regression tests for collapsed-viewport horizontal-overflow false positives."""

from __future__ import annotations

from agent.harness.verification import audit_dom_payload
from agent.harness.visual_quality import evaluate_visual_quality


def test_collapsed_viewport_does_not_report_horizontal_overflow() -> None:
    """A collapsed/hidden WebView2 preview pane (e.g. innerWidth=2) must not trigger overflow."""
    for width in (0, 2, 199):
        dom_findings = audit_dom_payload({"scroll_width": 152, "inner_width": width})
        assert all(f.code != "horizontal-overflow" for f in dom_findings)

        vis_findings = evaluate_visual_quality({"scroll_width": 152, "inner_width": width})
        assert all(f.code != "horizontal-overflow" for f in vis_findings)


def test_real_viewport_reports_horizontal_overflow() -> None:
    dom_findings = audit_dom_payload({"scroll_width": 1400, "inner_width": 1280})
    assert [f.code for f in dom_findings] == ["horizontal-overflow"]

    vis_findings = evaluate_visual_quality({"scroll_width": 1400, "inner_width": 1280})
    assert [f.code for f in vis_findings] == ["horizontal-overflow"]
