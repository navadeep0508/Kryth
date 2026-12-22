"""Tests for the concrete visual quality evaluation harness.

Covers color parsing, WCAG contrast, typography scale adherence, spacing-grid
adherence, and aggregated evaluation. These are pure functions; no browser is
required.
"""

from __future__ import annotations

from agent.harness.visual_quality import (
    WCAG_AA_LARGE,
    WCAG_AA_NORMAL,
    VisualFinding,
    contrast_grade,
    contrast_ratio,
    evaluate_contrast,
    evaluate_spacing,
    evaluate_typography,
    evaluate_visual_quality,
    parse_color,
    relative_luminance,
)


# ── color parsing ─────────────────────────────────────────────────────────


def test_parse_color_hex_variants():
    assert parse_color("#000") == (0.0, 0.0, 0.0, 1.0)
    assert parse_color("#fff") == (1.0, 1.0, 1.0, 1.0)
    assert parse_color("#0000") == (0.0, 0.0, 0.0, 0.0)
    assert parse_color("#0000ff") == (0.0, 0.0, 1.0, 1.0)
    assert parse_color("#0000ff80") == (0.0, 0.0, 1.0, 0.5019607843137255)


def test_parse_color_rgb():
    assert parse_color("rgb(0, 0, 0)") == (0.0, 0.0, 0.0, 1.0)
    assert parse_color("rgb(255, 255, 255)") == (1.0, 1.0, 1.0, 1.0)
    assert parse_color("rgba(255, 0, 0, 0.5)") == (1.0, 0.0, 0.0, 0.5)


def test_parse_color_uncheckable():
    assert parse_color("transparent") is None
    assert parse_color("currentColor") is None
    assert parse_color("") is None
    assert parse_color("not-a-color") is None


# ── luminance / contrast ──────────────────────────────────────────────────


def test_relative_luminance_bounds():
    assert relative_luminance(0, 0, 0) == 0.0
    assert relative_luminance(1, 1, 1) == 1.0


def test_contrast_ratio_black_white():
    assert contrast_ratio((0, 0, 0, 1), (1, 1, 1, 1)) == 21.0
    assert contrast_ratio((1, 1, 1, 1), (0, 0, 0, 1)) == 21.0


def test_contrast_grade():
    assert contrast_grade(21.0) == "AAA"
    assert contrast_grade(7.0) == "AAA"
    assert contrast_grade(4.6) == "AA"
    assert contrast_grade(3.0) == "fail"  # normal text needs 4.5
    assert contrast_grade(2.0) == "fail"
    assert contrast_grade(None) == "uncheckable"


# ── evaluate_contrast ─────────────────────────────────────────────────────


def test_evaluate_contrast_passes_returns_none():
    assert evaluate_contrast("#000000", "#ffffff") is None


def test_evaluate_contrast_fails_returns_finding():
    f = evaluate_contrast("#808080", "#ffffff")
    assert f is not None
    assert f.code == "contrast-fail"
    assert f.severity == "error"
    assert "WCAG AA" in f.message


def test_evaluate_contrast_large_text_threshold():
    # #808080 on white fails normal (4.5) but passes large (3.0).
    normal = evaluate_contrast("#808080", "#ffffff", font_size_px=14, font_weight=400)
    assert normal is not None
    large = evaluate_contrast("#808080", "#ffffff", font_size_px=20, font_weight=400)
    assert large is None


def test_evaluate_contrast_unreadable_foreground_is_reported_not_passed():
    # Phase 3.1: a colour that cannot be resolved is an explicit warning, so an
    # element is never silently counted as passing.
    finding = evaluate_contrast("transparent", "#ffffff")
    assert finding is not None
    assert finding.code == "contrast-unsupported"
    assert finding.severity == "warning"


# ── evaluate_typography ───────────────────────────────────────────────────


def test_evaluate_typography_on_scale_returns_none():
    assert evaluate_typography(14) is None
    assert evaluate_typography(16) is None
    assert evaluate_typography(10) is None


def test_evaluate_typography_off_scale_returns_finding():
    f = evaluate_typography(15)
    assert f is not None
    assert f.code == "typography-off-scale"
    assert f.severity == "warning"

    f = evaluate_typography(18)
    assert f is not None


def test_evaluate_typography_none_returns_none():
    assert evaluate_typography(None) is None


# ── evaluate_spacing ──────────────────────────────────────────────────────


def test_evaluate_spacing_on_grid_returns_none():
    assert evaluate_spacing(8) is None
    assert evaluate_spacing(16) is None
    assert evaluate_spacing(0) is None


def test_evaluate_spacing_off_grid_returns_finding():
    f = evaluate_spacing(10)
    assert f is not None
    assert f.code == "spacing-off-grid"
    assert f.severity == "warning"

    f = evaluate_spacing(10, property_name="margin")
    assert "margin" in f.message


def test_evaluate_spacing_none_returns_none():
    assert evaluate_spacing(None) is None


# ── evaluate_visual_quality (aggregation) ─────────────────────────────────


def test_evaluate_visual_quality_aggregates_findings():
    payload = {
        "computed": [
            {
                "element": "h1",
                "text": "Hello",
                "color": "#808080",
                "background_color": "#ffffff",
                "font_size_px": 15,  # off scale
                "font_weight": 400,
                "margin": 10,  # off grid
                "padding": 8,
            },
            {
                "element": "p",
                "text": "Body",
                "color": "#000000",
                "background_color": "#ffffff",
                "font_size_px": 14,
                "font_weight": 400,
                "margin": 8,
            },
        ],
        "scroll_width": 1400,
        "inner_width": 1280,
    }
    findings = evaluate_visual_quality(payload)
    codes = {f.code for f in findings}
    assert "contrast-fail" in codes
    assert "typography-off-scale" in codes
    assert "spacing-off-grid" in codes
    assert "horizontal-overflow" in codes
    assert all(isinstance(f, VisualFinding) for f in findings)


def test_evaluate_visual_quality_clean_page():
    payload = {
        "computed": [
            {
                "element": "p",
                "text": "Body",
                "color": "#000000",
                "background_color": "#ffffff",
                "font_size_px": 14,
                "font_weight": 400,
                "margin": 8,
            }
        ],
        "scroll_width": 1280,
        "inner_width": 1280,
    }
    assert evaluate_visual_quality(payload) == []


def test_evaluate_visual_quality_custom_scale():
    payload = {
        "computed": [
            {
                "element": "p",
                "text": "Body",
                "color": "#000000",
                "background_color": "#ffffff",
                "font_size_px": 14,
                "font_weight": 400,
            }
        ]
    }
    # 14px is on the custom scale.
    assert evaluate_visual_quality(payload, tokens={"type_scale": (14, 16)}) == []
    # 14px is off the custom scale.
    assert len(evaluate_visual_quality(payload, tokens={"type_scale": (16, 20)})) == 1
