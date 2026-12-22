"""Phase 2.8: capture one genuine WebView2 screenshot from the running app.

Transport used (no new bridge command, no sidecar protocol change):

    this script --CDP(WebView2 debug port)--> app UI webview
      --window.__TAURI_INTERNALS__.invoke('browser_action', ...)--> Rust
      --browser::BrowserManager::execute_action--> WebView2 child (real page)
      --Page.captureScreenshot--> PNG on disk

The `browser_action` command is the exact command the desktop frontend calls
when it receives `browser_action_request`. The benchmark process only replaces
the thin event hop, because `KrythService` has no command that dispatches a
browser action itself (see docs/DEVELOPMENT_STATUS.md, Phase 2.8).

Usage:
    python benchmarks/ui_quality/live_desktop_capture.py [--debug-port 9333] \
        [--html PATH] [--name OUT_STEM] [--out-dir DIR]

Start the app first with remote debugging enabled:

    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
        npm run tauri:dev

This script never writes into `benchmarks/ui_quality/baseline/`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.harness.verification import build_dom_audit_script  # noqa: E402
from agent.harness.visual_capture import (  # noqa: E402
    parse_computed_styles,
    verify_screenshot_file,
)
from agent.harness.visual_quality import (  # noqa: E402
    HEADING_TAGS,
    build_computed_styles_script,
    evaluate_visual_quality,
    parse_type_tokens,
)
from agent.harness.visual_capture import to_visual_payload  # noqa: E402

BASELINE_DIR = ROOT / "benchmarks" / "ui_quality" / "baseline"
TOKENS_CSS = ROOT / "apps" / "desktop" / "src" / "styles" / "tokens.css"
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase28"
PAGE_FILE = BASELINE_DIR / "saas_landing.html"
TARGET_WIDTH = 1440
TARGET_HEIGHT = 900
# The main window must be larger than the target CSS viewport, because
# `set_bounds` clamps the browser pane to the window client area.
WINDOW_WIDTH = 2000
WINDOW_HEIGHT = 1400


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        return


def serve(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=str(directory)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def list_targets(port: int) -> list[dict[str, Any]]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wait_for_target(port: int, timeout: float = 240.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            targets = [t for t in list_targets(port) if t.get("type") == "page"]
            for target in targets:
                url = str(target.get("url") or "")
                if "localhost:1420" in url or url.startswith("tauri://"):
                    return target
            if targets:
                return targets[0]
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
        time.sleep(2.0)
    raise RuntimeError(
        f"No WebView2 page target on port {port} within {timeout:.0f}s. Last error: {last_error or 'none'}"
    )


class Cdp:
    """Minimal CDP client over the WebView2 remote debugging endpoint."""

    def __init__(self, ws: Any, target_id: str) -> None:
        self._ws = ws
        self.target_id = target_id
        self._next_id = 0

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._next_id += 1
        msg_id = self._next_id
        await self._ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=60)
            data = json.loads(raw)
            if data.get("id") != msg_id:
                continue
            if "error" in data:
                raise RuntimeError(f"{method} failed: {data['error']}")
            return data.get("result") or {}

    async def evaluate(self, expression: str, await_promise: bool = True) -> Any:
        result = await self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": await_promise,
                "returnByValue": True,
            },
        )
        if result.get("exceptionDetails"):
            raise RuntimeError(f"page exception: {result['exceptionDetails']}")
        return (result.get("result") or {}).get("value")


def build_invoke_js(command: str, args: dict[str, Any]) -> str:
    """JS that calls one of the app's own Tauri commands."""
    return "window.__TAURI_INTERNALS__.invoke(" + json.dumps(command) + ", " + json.dumps(args) + ")"


async def run(
    debug_port: int,
    page_file: Path = PAGE_FILE,
    name: str = "saas_landing_desktop",
    out_dir: Path = EVIDENCE_DIR,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
    tab_id: str = "tab-1",
    request_width: int | None = None,
    request_height: int | None = None,
) -> dict[str, Any]:
    """Capture one page.

    `width`/`height` are the expected CSS viewport (checked before capture).
    `request_width`/`request_height` are the pane bounds to ask the app for;
    at DPR 1.25 the child webview rounds up by 1 CSS px, so the caller can ask
    for 389 to obtain a true 390 CSS viewport. The live value is always read
    back and recorded, never assumed.
    """
    req_w = request_width or width
    req_h = request_height or height
    from websockets.asyncio.client import connect

    evidence: dict[str, Any] = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "debug_port": debug_port,
        "page_file": str(page_file),
        "name": name,
        "requested_css_viewport": {"width": width, "height": height},
        "requested_pane_bounds": {"width": req_w, "height": req_h},
        "tab_id": tab_id,
    }
    EVIDENCE_DIR_RESOLVED = out_dir

    target = wait_for_target(debug_port)
    evidence["target"] = {"id": target.get("id"), "url": target.get("url"), "title": target.get("title")}
    ws_url = target.get("webSocketDebuggerUrl")
    if not ws_url:
        raise RuntimeError("WebView2 target has no webSocketDebuggerUrl.")

    httpd, base_url = serve(page_file.parent)
    page_url = f"{base_url}/{page_file.name}"
    evidence["page_url"] = page_url

    try:
        async with connect(ws_url, max_size=None, open_timeout=20) as ws:
            cdp = Cdp(ws, target["id"])
            await cdp.send("Runtime.enable")

            # 0. The Tauri IPC bridge is injected by the app bundle. A target can
            #    exist before that script runs, so wait for it instead of failing.
            bridge_deadline = time.monotonic() + 120
            bridge_ready = False
            while time.monotonic() < bridge_deadline:
                kind = await cdp.evaluate("typeof window.__TAURI_INTERNALS__", await_promise=False)
                if kind == "object":
                    bridge_ready = True
                    break
                await asyncio.sleep(1.0)
            evidence["tauri_bridge_ready"] = bridge_ready
            if not bridge_ready:
                raise RuntimeError("The app page never exposed window.__TAURI_INTERNALS__.")

            # 1. Open the page in the internal browser at the exact CSS size.
            #    `browser_open` is the command the desktop frontend uses; unlike
            #    `browser_set_bounds` it does not clamp the child webview to the
            #    window client area, so the viewport can be the requested size.
            evidence["open"] = await cdp.evaluate(
                build_invoke_js(
                    "browser_open",
                    {
                        "tabId": tab_id,
                        "url": page_url,
                        "x": 0,
                        "y": 0,
                        "width": req_w,
                        "height": req_h,
                        "incognito": False,
                    },
                )
            )

            # 2. Wait for the page to reach readyState complete.
            ready: dict[str, Any] = {}
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                state = await cdp.evaluate(build_invoke_js("browser_action", {"action": "read_state", "params": {}}))
                ready = {"attempt": state}
                if isinstance(state, dict) and state.get("ok") and state.get("ready_state") == "complete":
                    break
                await asyncio.sleep(0.5)
            live = ready.get("attempt") or {}
            evidence["ready_state"] = live.get("ready_state")
            evidence["live_viewport_before_capture"] = {
                "width": live.get("viewport_width"),
                "height": live.get("viewport_height"),
            }

            # 5. Live computed styles through the existing `evaluate` JS path.
            styles_script = build_computed_styles_script()
            styles_raw = await cdp.evaluate(
                build_invoke_js("browser_action", {"action": "evaluate", "params": {"script": styles_script}})
            )
            styles_text = (styles_raw or {}).get("text") if isinstance(styles_raw, dict) else None
            report = parse_computed_styles(styles_text or "")
            EVIDENCE_DIR_RESOLVED.mkdir(parents=True, exist_ok=True)
            styles_path = EVIDENCE_DIR_RESOLVED / f"{name}_computed_styles.json"
            styles_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
            evidence["computed_styles"] = {
                "path": str(styles_path),
                "ok": report.ok,
                "collected_count": report.collected_count,
                "issues": report.issues,
                "viewport": report.viewport,
                "document": report.document,
                "sample": report.elements[:3],
            }
            visual_findings: list[dict[str, Any]] = []
            if report.elements:
                payload = to_visual_payload(report)
                # Judge against the real KRYTH tokens, not a hard-coded scale.
                type_tokens = parse_type_tokens(TOKENS_CSS.read_text(encoding="utf-8"))
                for finding in evaluate_visual_quality(
                    payload,
                    tokens={
                        "type_scale": type_tokens.sizes,
                        "display_scale": type_tokens.display_sizes,
                        "heading_tags": tuple(HEADING_TAGS),
                    },
                ):
                    visual_findings.append(
                        {
                            "code": finding.code,
                            "message": finding.message,
                            "element": finding.element,
                            "severity": finding.severity,
                        }
                    )
            evidence["visual_findings"] = visual_findings

            # 6. Real PNG capture with a pre-capture viewport check.
            capture = await cdp.evaluate(
                build_invoke_js(
                    "browser_action",
                    {
                        "action": "capture_screenshot",
                        "params": {
                            "expected_width": width,
                            "expected_height": height,
                        },
                    },
                )
            )
            evidence["capture"] = capture
            produced = (capture or {}).get("screenshot_path") if isinstance(capture, dict) else None
            if not produced:
                evidence["screenshot"] = {"ok": False, "reason": "no screenshot_path returned"}
            else:
                out_png = EVIDENCE_DIR_RESOLVED / f"{name}.png"
                shutil.copyfile(produced, out_png)
                dpr = float((capture or {}).get("device_pixel_ratio") or 1.0)
                verification = verify_screenshot_file(
                    out_png,
                    expected_width=width,
                    expected_height=height,
                    device_pixel_ratio=dpr,
                    # A half-pixel at DPR 1.25 (390 -> 487.5) may round down; the
                    # live CSS viewport was already verified before capture.
                    tolerance_px=1,
                )
                evidence["screenshot"] = {
                    **verification.to_dict(),
                    "source_capture": produced,
                    "capture_timestamp_ms": (capture or {}).get("capture_timestamp_ms"),
                    "reported_width": (capture or {}).get("screenshot_width"),
                    "reported_height": (capture or {}).get("screenshot_height"),
                    "reported_bytes": (capture or {}).get("screenshot_bytes"),
                    "live_viewport": {
                        "width": (capture or {}).get("viewport_width"),
                        "height": (capture or {}).get("viewport_height"),
                        "device_pixel_ratio": dpr,
                    },
                }

            # 7. DOM audit on the same live page.
            audit = await cdp.evaluate(
                build_invoke_js(
                    "browser_action",
                    {"action": "evaluate", "params": {"script": f"return ({build_dom_audit_script()});"}},
                )
            )
            evidence["dom_audit_payload"] = (audit or {}).get("text") if isinstance(audit, dict) else None
    finally:
        httpd.shutdown()
        httpd.server_close()

    evidence["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    EVIDENCE_DIR_RESOLVED.mkdir(parents=True, exist_ok=True)
    summary_path = EVIDENCE_DIR_RESOLVED / f"{name}_evidence.json"
    summary_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
    evidence["summary_path"] = str(summary_path)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--html", type=Path, default=PAGE_FILE, help="HTML file to serve and capture")
    parser.add_argument("--name", default="saas_landing_desktop", help="Output file stem")
    parser.add_argument("--out-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args()
    result = asyncio.run(run(args.debug_port, args.html.resolve(), args.name, args.out_dir.resolve()))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    shot = result.get("screenshot") or {}
    return 0 if shot.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
