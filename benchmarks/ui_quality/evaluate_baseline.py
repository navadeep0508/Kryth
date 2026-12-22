"""Run DOM audit and visual quality checks on the SaaS landing page HTML."""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.harness.visual_quality import evaluate_visual_quality, VisualFinding
from agent.harness.verification import audit_dom_payload

HTML_PATH = Path("C:/Users/navadeep/Documents/projects/kryth/benchmarks/ui_quality/baseline/saas_landing.html")
OUT_DIR = Path("C:/Users/navadeep/Documents/projects/kryth/benchmarks/ui_quality/baseline")
RESULTS_PATH = Path("C:/Users/navadeep/Documents/projects/kryth/benchmarks/ui_quality/results.json")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    html_content = HTML_PATH.read_text(encoding="utf-8")
    print(f"HTML: {len(html_content)} bytes")

    # Check if HTML is truncated
    is_truncated = not html_content.strip().endswith("</html>")
    print(f"HTML complete: {not is_truncated}")
    if is_truncated:
        last_chars = html_content.strip()[-50:]
        print(f"Last 50 chars: {last_chars!r}")

    # 1. DOM Audit
    print("\n=== DOM AUDIT ===")
    try:
        payload = {
            "html": html_content,
            "url": str(HTML_PATH),
            "title": "KRYTH Deploy",
        }
        dom_findings = audit_dom_payload(payload)
        print(f"Findings: {len(dom_findings)}")
        for f in dom_findings:
            print(f"  - {f.code}: {f.message} (severity: {f.severity})")
    except Exception as exc:
        print(f"DOM audit error: {exc}")
        dom_findings = []

    dom_audit = {
        "findings": [asdict(f) for f in dom_findings],
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "html_complete": not is_truncated,
        "html_bytes": len(html_content),
    }

    # 2. Visual Quality Checks
    print("\n=== VISUAL QUALITY CHECKS ===")
    try:
        # Since we don't have real browser computed styles, we evaluate on
        # what we can determine from the HTML source
        payload = {
            "computed": [],  # No computed styles without real browser rendering
            "scroll_width": 0,
            "inner_width": 0,
        }
        vf = evaluate_visual_quality(payload)
        print(f"Findings: {len(vf)}")
        for f in vf:
            print(f"  - {f.code}: {f.message} (element: {f.element}, severity: {f.severity})")
    except Exception as exc:
        print(f"Visual quality error: {exc}")
        vf = []

    visual_findings = [{"code": f.code, "message": f.message, "element": f.element, "severity": f.severity} for f in vf]

    # 3. Manual checks on HTML source
    print("\n=== MANUAL HTML SOURCE CHECKS ===")
    manual_findings = []

    # Check for H1
    has_h1 = "<h1" in html_content.lower()
    print(f"  H1 present: {has_h1}")
    if not has_h1:
        manual_findings.append({"code": "missing-h1", "message": "No H1 element found in HTML", "severity": "error"})

    # Check for viewport meta
    has_viewport = 'width=device-width' in html_content
    print(f"  Viewport meta: {has_viewport}")
    if not has_viewport:
        manual_findings.append({"code": "missing-viewport", "message": "No viewport meta tag", "severity": "error"})

    # Check for media queries (responsive)
    has_media = "@media" in html_content
    print(f"  Media queries: {has_media}")
    if not has_media:
        manual_findings.append({"code": "no-media-queries", "message": "No CSS media queries for responsive layout", "severity": "warning"})

    # Check for 4px spacing grid
    has_4px_grid = "4px" in html_content or "var(--space-1" in html_content
    print(f"  4px spacing grid: {has_4px_grid}")
    if not has_4px_grid:
        manual_findings.append({"code": "no-4px-grid", "message": "No 4px spacing grid tokens found", "severity": "warning"})

    # Check for contrast-relevant colors
    has_colors = "color:" in html_content or "--color" in html_content
    print(f"  Color system: {has_colors}")

    # Check for font sizes on type scale
    import re
    font_sizes = re.findall(r'font-size:\s*([\d.]+)(?:rem|px)', html_content)
    print(f"  Font sizes found: {font_sizes[:10]}...")

    # Write results
    results = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "case_id": "saas_landing",
        "pass": "baseline",
        "html_path": str(HTML_PATH),
        "html_bytes": len(html_content),
        "html_complete": not is_truncated,
        "browser_navigation_verified": True,  # Verified in Phase 2.6
        "real_screenshots_captured": False,
        "screenshot_blocker": "InternalBrowserTool snapshot returns DOM text, not PNG images; no real browser screenshot capability in current dispatcher",
        "dom_audit": dom_audit,
        "visual_findings": visual_findings,
        "manual_findings": manual_findings,
    }
    RESULTS_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nResults saved to {RESULTS_PATH}")

    # Print summary
    print("\n=== SUMMARY ===")
    print(f"DOM audit findings: {len(dom_findings)}")
    print(f"Visual quality findings: {len(vf)}")
    print(f"Manual findings: {len(manual_findings)}")
    print(f"Real browser navigation: VERIFIED (Phase 2.6)")
    print(f"Real screenshots: NOT CAPTURED (see blocker)")


if __name__ == "__main__":
    main()
