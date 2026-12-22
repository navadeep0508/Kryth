"""Token-aware typography tests (Phase 2.9).

The evaluator must judge a page against the real KRYTH type tokens and must
not call a legitimate display heading or an icon glyph a defect.
"""

from __future__ import annotations

import json

from agent.harness.visual_quality import (
    HEADING_TAGS,
    TypeTokens,
    classify_typography,
    evaluate_visual_quality,
    is_icon_glyph,
    parse_type_tokens,
    rem_to_px,
)

TOKENS_CSS = """
:root {
  --font-display: 'Inter', sans-serif;
  --text-2xs: 10px;
  --text-xs: 11px;
  --text-sm: 12px;
  --text-base: 13px;
  --text-md: 14px;
  --text-lg: 16px;
  --text-xl: 20px;
  --weight-regular: 400;
  --weight-medium: 500;
  --weight-semibold: 600;
  --weight-bold: 700;
  --leading-tight: 1.25;
  --leading-normal: 1.5;
}
"""


def _element(size, tag="p", text="Body copy", weight="400", **extra):
    base = {
        "element": f"body > {tag}",
        "tag": tag,
        "text": text,
        "font_size_px": size,
        "font_weight": weight,
    }
    base.update(extra)
    return base


def test_rem_to_px_uses_root_font_size():
    assert rem_to_px("1rem") == 16.0
    assert rem_to_px("2.5rem") == 40.0
    assert rem_to_px("0.875rem") == 14.0
    assert rem_to_px("18px") == 18.0
    assert rem_to_px("1rem", root_font_px=20.0) == 20.0
    assert rem_to_px("auto") is None
    assert rem_to_px(None) is None


def test_parse_type_tokens_reads_the_real_scale():
    tokens = parse_type_tokens(TOKENS_CSS)
    assert tokens.sizes == (10.0, 11.0, 12.0, 13.0, 14.0, 16.0, 20.0)
    assert tokens.weights == (400, 500, 600, 700)
    assert tokens.leading == (1.25, 1.5)
    assert 40.0 in tokens.display_sizes


def test_parse_type_tokens_converts_rem_tokens():
    tokens = parse_type_tokens(":root { --text-lg: 1rem; --text-xl: 1.5rem; }")
    assert tokens.sizes == (16.0, 24.0)


def test_is_icon_glyph_recognises_symbols_not_words():
    assert is_icon_glyph("★")
    assert is_icon_glyph("→")
    assert not is_icon_glyph("KRYTH")
    assert not is_icon_glyph("01 / CI")
    assert not is_icon_glyph("")
    assert not is_icon_glyph("A1")


def test_classify_typography_separates_matches_exceptions_glyphs_and_violations():
    tokens = parse_type_tokens(TOKENS_CSS)
    audit = classify_typography(
        [
            _element(16, tag="p", text="Body copy"),
            _element(40, tag="h1", text="Deploy code in seconds.", weight="700"),
            _element(18.72, tag="h3", text="Instant CI/CD", weight="700"),
            _element(24, tag="div", text="★"),
            _element(14.4, tag="footer", text="© 2024 KRYTH"),
            _element(20, tag="div", text="KRYTH Deploy", weight="800"),
        ],
        tokens,
    )
    assert [item["font_size_px"] for item in audit.token_matches] == [16.0, 14.4, 20.0]
    assert [item["font_size_px"] for item in audit.heading_exceptions] == [40.0]
    assert [item["text"] for item in audit.icon_glyphs] == ["★"]
    assert [item["font_size_px"] for item in audit.violations] == [18.72]
    assert audit.weight_deviations == [{"element": "body > div", "font_weight": 800}]


def test_classify_typography_flags_heading_off_the_display_scale():
    tokens = parse_type_tokens(TOKENS_CSS)
    audit = classify_typography([_element(41.5, tag="h1", text="Title")], tokens)
    assert audit.heading_exceptions == []
    assert len(audit.violations) == 1
    assert "not a heading display size" in audit.violations[0]["message"]


def _payload(elements):
    return {"computed": elements, "inner_width": 1440, "scroll_width": 1440}


def test_visual_quality_accepts_display_heading_and_ignores_glyph():
    payload = _payload(
        [
            _element(40, tag="h1", text="Deploy code in seconds.", weight="700"),
            _element(24, tag="div", text="★"),
        ]
    )
    findings = evaluate_visual_quality(
        payload,
        tokens={
            "type_scale": (10, 11, 12, 13, 14, 16, 20),
            "display_scale": (24, 32, 40, 48, 56, 64),
            "heading_tags": tuple(HEADING_TAGS),
        },
    )
    assert [f for f in findings if f.code == "typography-off-scale"] == []


def test_visual_quality_still_flags_unstyled_heading_and_off_scale_lead():
    payload = _payload(
        [
            _element(18.72, tag="h3", text="Instant CI/CD", weight="700"),
            _element(17.6, tag="p", text="Lead copy"),
        ]
    )
    findings = evaluate_visual_quality(
        payload,
        tokens={
            "type_scale": (10, 11, 12, 13, 14, 16, 20),
            "display_scale": (24, 32, 40, 48, 56, 64),
            "heading_tags": tuple(HEADING_TAGS),
        },
    )
    off_scale = sorted(f.message for f in findings if f.code == "typography-off-scale")
    assert len(off_scale) == 2
    assert any("18.72" in message for message in off_scale)
    assert any("17.6" in message for message in off_scale)


def test_visual_quality_without_display_scale_keeps_old_behaviour():
    payload = _payload([_element(40, tag="h1", text="Deploy code in seconds.", weight="700")])
    findings = evaluate_visual_quality(payload)
    assert any(f.code == "typography-off-scale" for f in findings)


def test_contrast_and_spacing_still_reported_alongside_typography():
    payload = _payload(
        [
            _element(
                16,
                tag="p",
                text="Low contrast",
                color="rgb(200, 200, 200)",
                background_color="#ffffff",
                margin=3,
            )
        ]
    )
    findings = evaluate_visual_quality(payload)
    codes = {f.code for f in findings}
    assert "contrast-fail" in codes
    assert "spacing-off-grid" in codes


def test_type_tokens_default_scale_is_the_ui_scale():
    assert TypeTokens(sizes=(10.0, 16.0)).all_allowed_sizes() == (
        10.0,
        16.0,
        24.0,
        32.0,
        40.0,
        48.0,
        56.0,
        64.0,
    )


def test_audit_script_writes_machine_readable_buckets(tmp_path):
    """The audit script classifies a real computed-style payload end to end."""
    from benchmarks.ui_quality.audit_page import audit

    styles = {
        "url": "http://127.0.0.1:1/page.html",
        "viewport": {"inner_width": 1440, "inner_height": 900},
        "document": {"scroll_width": 1440, "scroll_height": 900},
        "elements": [
            {
                "selector": "body > h1",
                "tag": "h1",
                "text": "Title",
                "font_size_px": 40,
                "font_weight": "700",
                "color": "rgb(255, 255, 255)",
                "background_color": "rgba(0, 0, 0, 0)",
                "padding": {"top": 0, "right": 0, "bottom": 0, "left": 0},
                "margin": {"top": 0, "right": 0, "bottom": 16, "left": 0},
            }
        ],
    }
    path = tmp_path / "styles.json"
    path.write_text(json.dumps(styles), encoding="utf-8")
    result = audit(path)
    assert result["typography_summary"]["heading_exceptions"] == 1
    assert result["typography_summary"]["violations"] == 0
    assert result["root_font_px"] == 16.0
