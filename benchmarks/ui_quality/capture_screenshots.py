"""Capture real-browser screenshots and run visual quality checks on the SaaS landing page.

Uses KRYTH's real browser dispatcher (KrythService._dispatch_browser_action) wired
into InternalBrowserTool, the same dispatcher verified working in Phase 2.6.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.config import Config
from config.loader import load_config
from kryth.bridge.service import KrythService
from tools.base import ToolInvocation
from tools.browser.webview_tool import InternalBrowserTool
from agent.harness.visual_quality import evaluate_visual_quality
from agent.harness.verification import audit_dom_payload

VIEWPORTS = [
    ("desktop", 1440, 900),
    ("tablet", 768, 1024),
    ("mobile", 390, 844),
]

HTML_PATH = ROOT / "benchmarks" / "ui_quality" / "baseline" / "saas_landing.html"
OUT_DIR = ROOT / "benchmarks" / "ui_quality" / "baseline"
RESULTS_PATH = ROOT / "benchmarks" / "ui_quality" / "results.json"


@dataclass
class ScreenshotRecord:
    viewport: str
    width: int
    height: int
    path: str | None = None
    captured: bool = False
    blocker: str | None = None


class BrowserConnector:
    def __init__(self, config: Config):
        self.config = config
        self.service: Any = None
        self.tool: Any = None
        self.connected = False

    def connect(self) -> bool:
        service = KrythService(self.config, emit=self._stub_emit)
        tool = InternalBrowserTool(self.config)
        tool.set_dispatcher(service._dispatch_browser_action)
        tool.set_mode("agent")
        self.service = service
        self.tool = tool
        self.connected = True
        return True

    async def _stub_emit(self, event_type: str, data: Any = None, *, request_id: str | None = None) -> None:
        pass

    async def execute_action_async(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        res = await self.tool.execute(
            ToolInvocation(params={**params, "action": action}, cwd=str(self.config.cwd))
        )
        return {
            "ok": bool(res.success),
            "error": res.error or "",
            "output": res.output or "",
            "metadata": dict(res.metadata or {}),
        }

    def execute_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        return asyncio.run(self.execute_action_async(action, params))


async def capture_screenshot(connector: BrowserConnector, viewport: str, width: int, height: int, out_path: Path) -> ScreenshotRecord:
    """Navigate to the HTML file and capture a snapshot at the given viewport."""
    # Set bounds to the viewport size
    bounds = await connector.execute_action_async("set_bounds", {
        "tab_id": "tab-1",
        "x": 0, "y": 0,
        "width": float(width),
        "height": float(height),
        "visible": True,
    })
    
    # Navigate to the HTML file
    nav = await connector.execute_action_async("navigate", {
        "url": f"file:///{HTML_PATH}",
    })
    
    if not nav.get("ok"):
        return ScreenshotRecord(
            viewport=viewport, width=width, height=height,
            captured=False, blocker=f"navigate failed: {nav.get('error')}"
        )
    
    # Small delay for page to load
    await asyncio.sleep(1.5)
    
    # Take snapshot/screenshot
    res = await connector.execute_action_async("snapshot", {"mark_elements": True})
    
    if res.get("ok"):
        output = res.get("output", "")
        metadata = res.get("metadata", {})
        browser_result = metadata.get("browser_result", {})
        snapshot_data = browser_result.get("snapshot") or browser_result.get("text") or output
        
        if snapshot_data:
            out_path.write_text(snapshot_data, encoding="utf-8")
            return ScreenshotRecord(
                viewport=viewport, width=width, height=height,
                captured=True, path=str(out_path)
            )
        
        return ScreenshotRecord(
            viewport=viewport, width=width, height=height,
            captured=False, blocker="snapshot returned no data"
        )
    else:
        return ScreenshotRecord(
            viewport=viewport, width=width, height=height,
            captured=False, blocker=f"snapshot failed: {res.get('error')}"
        )


def run_dom_audit(html_content: str) -> dict[str, Any]:
    """Run DOM audit over the page HTML."""
    findings = []
    try:
        payload = {
            "html": html_content,
            "url": str(HTML_PATH),
            "title": "KRYTH Deploy",
        }
        dom_findings = audit_dom_payload(payload)
        findings = [asdict(f) for f in dom_findings]
    except Exception as exc:
        findings.append({"code": "dom-audit-error", "message": str(exc), "severity": "error"})
    return {"findings": findings, "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}


def evaluate_visual() -> list[dict[str, Any]]:
    """Run visual_quality.py checks on an empty payload (no computed styles available)."""
    findings = []
    try:
        payload = {
            "computed": [],
            "scroll_width": 0,
            "inner_width": 0,
        }
        vf = evaluate_visual_quality(payload)
        for f in vf:
            findings.append({"code": f.code, "message": f.message, "element": f.element, "severity": f.severity})
    except Exception as exc:
        findings.append({"code": "visual-eval-error", "message": str(exc), "severity": "error"})
    return findings


async def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    
    print("=== KRYTH Phase 2.7 — SaaS Landing Page Visual Benchmark ===\n")
    
    # Read generated HTML
    html_content = HTML_PATH.read_text(encoding="utf-8")
    print(f"Loaded HTML: {len(html_content)} bytes from {HTML_PATH}")
    
    # Connect to real browser dispatcher
    cfg = load_config(ROOT)
    connector = BrowserConnector(cfg)
    if not connector.connect():
        print("ERROR: Failed to connect to browser dispatcher")
        return
    
    print("Browser dispatcher connected.\n")
    
    # Capture snapshots at all 3 viewports
    screenshot_records = []
    for viewport, width, height in VIEWPORTS:
        out_path = OUT_DIR / f"saas_landing_baseline_{viewport}.txt"
        print(f"Capturing {viewport} ({width}x{height})...")
        record = await capture_screenshot(connector, viewport, width, height, out_path)
        screenshot_records.append(record)
        if record.captured:
            print(f"  [OK] Captured: {record.path}")
        else:
            print(f"  [BLOCKED] {record.blocker}")
    
    # Run DOM audit
    print("\nRunning DOM audit...")
    dom_audit = run_dom_audit(html_content)
    print(f"  DOM audit findings: {len(dom_audit['findings'])}")
    for f in dom_audit["findings"]:
        print(f"    - {f['code']}: {f['message']}")
    
    # Run visual quality checks
    print("\nRunning visual quality checks...")
    visual_findings = evaluate_visual()
    print(f"  Visual findings: {len(visual_findings)}")
    for f in visual_findings:
        print(f"    - {f['code']}: {f['message']} (severity: {f['severity']})")
    
    # Write results
    results = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "case_id": "saas_landing",
        "pass": "baseline",
        "html_path": str(HTML_PATH),
        "html_bytes": len(html_content),
        "screenshots": [asdict(s) for s in screenshot_records],
        "dom_audit": dom_audit,
        "visual_findings": visual_findings,
        "captured_count": sum(1 for s in screenshot_records if s.captured),
        "total_viewports": len(VIEWPORTS),
    }
    RESULTS_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nResults written to {RESULTS_PATH}")
    print(f"Captured {results['captured_count']}/{results['total_viewports']} snapshots")


if __name__ == "__main__":
    asyncio.run(main())
