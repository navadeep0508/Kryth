"""Validate typography and visual findings against the real KRYTH tokens.

Reads a live computed-style payload (from the WebView2 capture) and the real
`apps/desktop/src/styles/tokens.css`, then classifies every font size as:

* a token match,
* a documented heading exception (display scale above the UI scale),
* an icon glyph (a shape, not type: not a typography defect),
* or a genuine violation.

Spacing and contrast findings are reported separately. No score is produced.

Usage:
    python benchmarks/ui_quality/audit_page.py \
        --styles <computed_styles.json> \
        --out <audit.json>
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.harness.visual_quality import (  # noqa: E402
    HEADING_TAGS,
    PX_TOLERANCE,
    classify_typography,
    evaluate_visual_quality,
    parse_type_tokens,
)
from agent.harness.visual_capture import parse_computed_styles  # noqa: E402

TOKENS_CSS = ROOT / "apps" / "desktop" / "src" / "styles" / "tokens.css"
ROOT_FONT_PX = 16.0


def normalize_elements(report_elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "element": element.get("selector") or element.get("tag") or "element",
            "tag": element.get("tag"),
            "text": element.get("text"),
            "font_size_px": element.get("font_size_px"),
            "font_weight": element.get("font_weight"),
            "color": element.get("color"),
            "background_color": element.get("background_color"),
            "background_stack": element.get("background_stack") or [],
            "background_image_stack": element.get("background_image_stack") or [],
            "margin": _max_side(element.get("margin")),
            "padding": _max_side(element.get("padding")),
            "gap": element.get("gap"),
        }
        for element in report_elements
    ]


def _max_side(sides: Any) -> float | None:
    if not isinstance(sides, dict):
        return None
    values = [v for v in sides.values() if isinstance(v, (int, float))]
    return float(max(values)) if values else None


def audit(styles_path: Path) -> dict[str, Any]:
    tokens = parse_type_tokens(TOKENS_CSS.read_text(encoding="utf-8"), root_font_px=ROOT_FONT_PX)
    raw = json.loads(styles_path.read_text(encoding="utf-8"))
    report = parse_computed_styles(raw)
    elements = normalize_elements(report.elements)

    typography = classify_typography(elements, tokens)

    payload = {
        "computed": elements,
        "inner_width": report.viewport.get("inner_width"),
        "scroll_width": report.document.get("scroll_width"),
    }
    findings = evaluate_visual_quality(
        payload,
        tokens={
            "type_scale": tokens.sizes,
            "display_scale": tokens.display_sizes,
            "heading_tags": tuple(HEADING_TAGS),
            "spacing_grid_px": 4.0,
        },
    )
    by_code: dict[str, list[dict[str, Any]]] = {}
    for finding in findings:
        by_code.setdefault(finding.code, []).append(asdict(finding))

    sizes = Counter(
        round(float(element["font_size_px"]), 3)
        for element in elements
        if isinstance(element.get("font_size_px"), (int, float))
    )
    rem_map = {
        round(size, 3): round(size / ROOT_FONT_PX, 4) for size in sorted(sizes)
    }

    return {
        "styles_path": str(styles_path),
        "url": report.url,
        "viewport": report.viewport,
        "root_font_px": ROOT_FONT_PX,
        "tokens": {
            "sizes_px": list(tokens.sizes),
            "weights": list(tokens.weights),
            "leading": list(tokens.leading),
            "display_scale_px": list(tokens.display_sizes),
            "tolerance_px": PX_TOLERANCE,
        },
        "observed": {
            "element_count": len(elements),
            "font_size_counts": dict(sorted(sizes.items())),
            "font_size_as_rem_at_16px": rem_map,
        },
        "typography": typography.to_dict(),
        "typography_summary": {
            "token_matches": len(typography.token_matches),
            "heading_exceptions": len(typography.heading_exceptions),
            "icon_glyphs_excluded": len(typography.icon_glyphs),
            "violations": len(typography.violations),
            "weight_deviations": len(typography.weight_deviations),
        },
        "findings_by_code": by_code,
        "counts_by_code": {code: len(items) for code, items in sorted(by_code.items())},
        "findings_total": len(findings),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--styles", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.styles)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("typography_summary", "counts_by_code", "tokens")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
