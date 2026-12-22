"""Alpha-composited contrast tests (Phase 3.1).

Every case here comes from a Phase 3.0 false positive: transparent or tinted
backgrounds were compared literally, so passing text was reported at ~1:1.
"""

from __future__ import annotations

from agent.harness.visual_quality import (
    BackgroundResolution,
    ContrastResult,
    composite_over,
    evaluate_contrast,
    evaluate_contrast_result,
    evaluate_visual_quality,
    parse_background_layer,
    resolve_effective_background,
)


def _ratio_for(fg, bg, **kwargs) -> float:
    result = evaluate_contrast_result(fg, bg, **kwargs)
    assert result.status in {"pass", "fail"}, result
    assert result.ratio is not None
    return result.ratio


# -- compositing primitives ------------------------------------------------


def test_composite_over_opaque_returns_foreground():
    assert composite_over((1.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 1.0)) == (1.0, 0.0, 0.0, 1.0)


def test_composite_over_half_alpha_mixes_channels():
    r, g, b, a = composite_over((1.0, 1.0, 1.0, 0.5), (0.0, 0.0, 0.0, 1.0))
    assert abs(r - 0.5) < 1e-9
    assert (g, b, a) == (0.5, 0.5, 1.0)


def test_parse_background_layer_keeps_transparent_as_zero_alpha():
    assert parse_background_layer("rgba(0, 0, 0, 0)") == (0.0, 0.0, 0.0, 0.0)
    assert parse_background_layer("transparent") == (0.0, 0.0, 0.0, 0.0)
    assert parse_background_layer("linear-gradient(#fff, #000)") is None


def test_resolve_composites_outermost_first():
    resolved = resolve_effective_background(["#0b1120", "rgba(255, 255, 255, 0.5)"])
    assert resolved.status == "resolved"
    assert resolved.layers_used == 2
    # 50% white over near-black lands mid-grey, not black and not white.
    assert resolved.color is not None
    assert 0.45 < resolved.color[0] < 0.55


def test_resolve_reports_unsupported_for_gradient_image():
    resolved: BackgroundResolution = resolve_effective_background(["#000"], ["linear-gradient(red, blue)"])
    assert resolved.status == "unsupported"
    assert resolved.color is None
    assert "background-image" in resolved.reason


def test_resolve_no_layers_uses_canvas_base():
    resolved = resolve_effective_background([])
    assert resolved.status == "resolved"
    assert resolved.color == (1.0, 1.0, 1.0, 1.0)


# -- Phase 3.0 false positives --------------------------------------------


def test_case_c_dark_text_on_transparent_over_cream_passes():
    """Phase 3.0 reported 1.06:1 for text on a transparent background."""
    ratio = _ratio_for("#57534e", "rgba(0, 0, 0, 0)", ancestor_backgrounds=["#fafaf9"])
    assert ratio > 7.0  # measured 7.30:1 by hand-compositing in Phase 3.0
    assert evaluate_contrast("#57534e", "rgba(0, 0, 0, 0)", ancestor_backgrounds=["#fafaf9"]) is None


def test_case_c_amber_on_cream_passes_aa():
    """#8a6d3b on cream measured 4.64:1 in Phase 3.0, reported as a failure."""
    finding = evaluate_contrast("#8a6d3b", "rgba(0, 0, 0, 0)", ancestor_backgrounds=["#fafaf9"])
    assert finding is None
    assert 4.5 < _ratio_for("#8a6d3b", "rgba(0, 0, 0, 0)", ancestor_backgrounds=["#fafaf9"]) < 4.8


def test_case_b_green_badge_tint_is_composited_not_compared_as_alpha():
    """rgba(34,197,94,0.15) on #0b1120 was reported as 1.00:1."""
    finding = evaluate_contrast(
        "#4ade80",
        "rgba(34, 197, 94, 0.15)",
        ancestor_backgrounds=["#0b1120"],
        font_size_px=12,
    )
    assert finding is None
    ratio = _ratio_for(
        "#4ade80", "rgba(34, 197, 94, 0.15)", ancestor_backgrounds=["#0b1120"], font_size_px=12
    )
    assert ratio > 4.5


def test_case_b_indigo_pill_two_nested_tints():
    """A nested tint (pill inside a translucent card) must composite both layers."""
    result = evaluate_contrast_result(
        "#c7d2fe",
        "rgba(99, 102, 241, 0.15)",
        ancestor_backgrounds=["#0b1120", "rgba(255, 255, 255, 0.08)"],
        font_size_px=13,
    )
    assert result.status == "pass"
    assert result.ratio is not None and result.ratio > 4.5


def test_translucent_foreground_is_composited_before_measuring():
    solid = _ratio_for("#ffffff", "#0b1120")
    faded = _ratio_for("rgba(255, 255, 255, 0.7)", "#0b1120")
    assert faded < solid
    assert faded > 4.5


# -- unsupported / uncertain ----------------------------------------------


def test_gradient_background_returns_unsupported_not_a_ratio():
    finding = evaluate_contrast(
        "#ffffff",
        "rgba(0, 0, 0, 0)",
        ancestor_backgrounds=["#0b1120"],
        background_images=["linear-gradient(90deg, #111, #eee)"],
    )
    assert finding is not None
    assert finding.code == "contrast-unsupported"
    assert "No ratio is reported" in finding.message
    assert ":1" not in finding.message.split("Contrast not evaluated:")[1]


def test_background_image_none_does_not_block_evaluation():
    finding = evaluate_contrast(
        "#000000",
        "#ffffff",
        ancestor_backgrounds=[],
        background_images=["none"],
    )
    assert finding is None


def test_unparseable_background_color_is_unsupported_not_passed():
    finding = evaluate_contrast("#ffffff", "color-mix(in srgb, red, blue)")
    assert finding is not None
    assert finding.code == "contrast-unsupported"


def test_transparent_foreground_is_flagged_unverifiable():
    finding = evaluate_contrast("transparent", "#ffffff")
    assert finding is not None
    assert finding.code == "contrast-unsupported"
    assert "foreground" in finding.message


def test_no_background_data_returns_none_without_claiming_a_pass():
    assert evaluate_contrast("#000000", None) is None
    assert evaluate_contrast_result("#000000", None).status == "no-data"


def test_fully_transparent_stack_is_judged_against_white_canvas():
    # White text over a transparent page is invisible in a real browser.
    finding = evaluate_contrast("#ffffff", "rgba(0, 0, 0, 0)", ancestor_backgrounds=["rgba(0, 0, 0, 0)"])
    assert finding is not None
    assert finding.code == "contrast-fail"
    assert "1.00:1" in finding.message


def test_dark_text_over_transparent_stack_passes_against_white_canvas():
    assert evaluate_contrast("#111827", "rgba(0, 0, 0, 0)", ancestor_backgrounds=[]) is None


# -- aggregation -----------------------------------------------------------


def test_aggregate_passes_ancestor_stack_to_contrast():
    payload = {
        "computed": [
            {
                "element": "body > section > p",
                "tag": "p",
                "text": "Cream page, transparent paragraph",
                "color": "#57534e",
                "background_color": "rgba(0, 0, 0, 0)",
                "background_stack": ["rgb(250, 250, 249)"],
                "background_image_stack": [],
                "font_size_px": 16,
                "font_weight": "400",
            }
        ],
        "inner_width": 390,
        "scroll_width": 390,
    }
    codes = [f.code for f in evaluate_visual_quality(payload)]
    assert "contrast-fail" not in codes


def test_aggregate_reports_unsupported_contrast_separately():
    payload = {
        "computed": [
            {
                "element": "body > header",
                "tag": "header",
                "text": "On a gradient",
                "color": "#ffffff",
                "background_color": "rgba(0, 0, 0, 0)",
                "background_stack": ["rgb(11, 17, 32)"],
                "background_image_stack": ["linear-gradient(90deg, #111, #333)"],
                "font_size_px": 16,
                "font_weight": "400",
            }
        ]
    }
    findings = evaluate_visual_quality(payload)
    codes = [f.code for f in findings]
    assert codes.count("contrast-unsupported") == 1
    assert "contrast-fail" not in codes


def test_contrast_result_dataclass_is_explicit():
    result = evaluate_contrast_result("#000000", "#ffffff")
    assert isinstance(result, ContrastResult)
    assert result.status == "pass"
    assert result.threshold == 4.5
