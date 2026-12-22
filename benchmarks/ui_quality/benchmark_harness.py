"""KRYTH Phase 2.8 — Visual quality benchmark harness.

Runs website-quality benchmarks through the real KRYTH pipeline and records
concrete evidence. Honest execution:

- Never fabricates browser results or screenshots.
- Never labels a generated image as a real-browser capture.
- If the browser / sidecar cannot launch, records a blocker and stops the
  affected benchmark (never claims mobile verification without rendering at the
  mobile viewport).

Phase 2.8 pipeline, per case and per viewport (1440x900, 768x1024, 390x844):

1. Navigate to the generated website (served over HTTP; WebView2 refuses
   ``file://`` URLs).
2. Verify page readiness (``readyState`` from the live page).
3. Extract live computed styles through the existing JS evaluation channel
   (``get_computed_styles`` -> ``agent.harness.visual_quality`` script).
4. Run the DOM audit (``agent.harness.verification.audit_dom_payload``).
5. Run ``visual_quality.evaluate_visual_quality`` on the live payload.
6. Capture a real PNG through WebView2 ``Page.captureScreenshot``.
7. Validate the PNG: signature, IHDR dimensions, non-blank content.
8. Save structured findings next to the artifacts.

Baseline artifacts are immutable: an existing ``baseline/`` file is never
overwritten.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

# Ensure the repo root is on sys.path when run as a script.
ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Phase 1 visual quality checks (the Visual Critic responsibility).
try:  # allows import when cwd is not the repo root
    from agent.harness.visual_capture import (
        CaptureValidationError,
        assert_writable_artifact,
        parse_computed_styles,
        to_visual_payload,
        verify_screenshot_file,
    )
    from agent.harness.visual_quality import (
        VisualFinding,
        evaluate_visual_quality,
    )
    from agent.harness.verification import audit_dom_payload, build_dom_audit_script
except Exception:  # pragma: no cover - import guard
    CaptureValidationError = None  # type: ignore
    assert_writable_artifact = None  # type: ignore
    parse_computed_styles = None  # type: ignore
    to_visual_payload = None  # type: ignore
    verify_screenshot_file = None  # type: ignore
    VisualFinding = None  # type: ignore
    evaluate_visual_quality = None  # type: ignore
    audit_dom_payload = None  # type: ignore
    build_dom_audit_script = None  # type: ignore

# Real browser tool + dispatcher (KrythService._dispatch_browser_action).
try:
    from config.config import Config
    from kryth.bridge.service import KrythService
    from tools.base import ToolInvocation
    from tools.browser.webview_tool import InternalBrowserTool
except Exception:  # pragma: no cover - import guard
    Config = None  # type: ignore
    KrythService = None  # type: ignore
    ToolInvocation = None  # type: ignore
    InternalBrowserTool = None  # type: ignore

UI_QUALITY_DIR = ROOT / "benchmarks" / "ui_quality"
BASELINE_DIR = UI_QUALITY_DIR / "baseline"
REFINED_DIR = UI_QUALITY_DIR / "refined"
CASES_DIR = UI_QUALITY_DIR / "benchmark_cases"
RESULTS_PATH = UI_QUALITY_DIR / "results.json"

# Identical viewport sizes across baseline and refined passes.
VIEWPORTS = [
    ("desktop", 1440, 900),
    ("tablet", 768, 1024),
    ("mobile", 390, 844),
]

CASE_IDS = ["saas_landing", "devtool_dashboard", "dev_portfolio"]

INSPECTION_VIEWPORT = ("desktop", 1440, 900)

# URL used for the single connection-probe action. Not a benchmark page — just
# a probe to confirm the dispatcher can reach a real browser.
PROBE_URL = "http://example.com"

READY_TIMEOUT_SECONDS = 10.0


class BlockerError(RuntimeError):
    """Raised when a benchmark step cannot execute (e.g. no real browser)."""


@dataclass
class ScreenshotRecord:
    viewport: str
    width: int
    height: int
    path: str | None = None
    captured: bool = False
    verified: bool = False
    blocker: str | None = None
    problems: list[str] = field(default_factory=list)
    png_width: int | None = None
    png_height: int | None = None
    png_bytes: int | None = None
    sha256: str | None = None
    device_pixel_ratio: float | None = None
    live_viewport: dict[str, int] | None = None
    capture_timestamp_ms: int | None = None
    image_stats: dict[str, Any] | None = None


@dataclass
class FindingRecord:
    code: str
    message: str
    element: str | None = None
    severity: str = "warning"


@dataclass
class ViewportEvidence:
    viewport: str
    width: int
    height: int
    screenshot: ScreenshotRecord | None = None
    ready_state: str | None = None
    computed_style_path: str | None = None
    computed_style_issues: list[str] = field(default_factory=list)
    element_count: int = 0
    visual_payload_path: str | None = None
    dom_audit: dict[str, Any] = field(default_factory=dict)
    visual_findings: list[FindingRecord] = field(default_factory=list)
    log: list[str] = field(default_factory=list)


@dataclass
class CaseResult:
    case_id: str
    name: str
    prompt_path: str
    status: str = "pending"  # pending | blocked | executed
    blocker: str | None = None
    model: str | None = None
    bridge_version: str | None = None
    skills: list[str] = field(default_factory=list)
    generated_source_path: str | None = None
    evidence: list[ViewportEvidence] = field(default_factory=list)
    execution_log: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    def log(self, message: str) -> None:
        self.execution_log.append(f"[{time.strftime('%H:%M:%S')}] {message}")


@dataclass
class BrowserProbe:
    """Result of attempting to connect to + probe the real browser dispatcher."""

    connected: bool = False
    probe_ok: bool = False
    connect_error: str | None = None
    probe_error: str | None = None
    missing_dependency: str | None = None


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:  # noqa: D401 - silence access log
        return


class SiteServer:
    """Serve generated HTML over HTTP so WebView2 can load it.

    `validate_http_url` in the Rust shell refuses `file://` URLs, so a local
    HTTP server is the supported way to render a generated page.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""

    def __enter__(self) -> "SiteServer":
        handler = partial(_QuietHandler, directory=str(self.directory))
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        self.base_url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        return self

    def url_for(self, file_name: str) -> str:
        return f"{self.base_url}/{file_name}"

    def __exit__(self, *exc_info: Any) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


class BrowserConnector:
    """Wraps `KrythService` + `InternalBrowserTool` with the real dispatcher.

    This is the smallest possible integration: it reuses KRYTH's own
    `KrythService._dispatch_browser_action` (the dispatcher registered in
    `kryth/bridge/service.py:_open_agent`) rather than building a second
    browser implementation.
    """

    def __init__(self, config: Any, dispatcher: Callable[[str, dict[str, Any]], Any] | None = None) -> None:
        self.config = config
        self.service: Any = None
        self.tool: Any = None
        self._dispatcher = dispatcher
        self._probe: BrowserProbe = BrowserProbe()

    def connect(self) -> bool:
        """Wire `InternalBrowserTool` to a real dispatcher.

        Returns True when the dispatcher is wired. Wiring succeeding does NOT
        mean a real browser is reachable — that is verified by `probe()`.
        """
        if InternalBrowserTool is None or ToolInvocation is None:
            self._probe.connect_error = (
                "InternalBrowserTool / ToolInvocation not importable in this environment."
            )
            return False
        dispatcher = self._dispatcher
        if dispatcher is None:
            if KrythService is None:
                self._probe.connect_error = "KrythService not importable in this environment."
                return False
            try:
                self.service = KrythService(self.config, emit=self._stub_emit)
                dispatcher = self.service._dispatch_browser_action
            except Exception as exc:  # noqa: BLE001
                self._probe.connect_error = (
                    f"Failed to wire dispatcher: {type(exc).__name__}: {exc}"
                )
                return False
        try:
            tool = InternalBrowserTool(self.config)
            tool.set_dispatcher(dispatcher)
            tool.set_mode("agent")
            self.tool = tool
            self._probe.connected = True
            return True
        except Exception as exc:  # noqa: BLE001
            self._probe.connect_error = f"Failed to wire dispatcher: {type(exc).__name__}: {exc}"
            return False

    async def _stub_emit(self, event_type: str, data: Any = None, *, request_id: str | None = None) -> None:
        """Stub emit for KrythService.

        The real frontend (Tauri) delivers `browser_action_request` to WebView2
        and returns `browser_action_response`. Without it the dispatcher's
        future times out after 15s, which is recorded as a blocker, never as a
        pass.
        """
        return None

    async def _execute_async(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.tool is None:
            return {"ok": False, "error": "Browser connector not initialized"}
        assert ToolInvocation is not None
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
        return asyncio.run(self._execute_async(action, params))

    def probe(self) -> BrowserProbe:
        """Attempt one real browser action (navigate) to verify connectivity."""
        if not self._probe.connected:
            self._probe.missing_dependency = (
                "Could not wire KRYTH's real browser dispatcher. See probe.connect_error."
            )
            return self._probe
        try:
            result = self.execute_action("navigate", {"url": PROBE_URL})
        except asyncio.TimeoutError:
            self._probe.probe_error = (
                "Browser probe timed out waiting for the real dispatcher to respond "
                "(no Tauri WebView2 frontend or browser extension connected)."
            )
            self._probe.missing_dependency = (
                "Tauri desktop application with embedded WebView2 running and "
                "connected to the Python bridge, OR the KRYTH Browser extension."
            )
            return self._probe
        except Exception as exc:  # noqa: BLE001
            self._probe.probe_error = f"Browser probe raised: {type(exc).__name__}: {exc}"
            return self._probe

        if result.get("ok"):
            self._probe.probe_ok = True
            return self._probe

        metadata = result.get("metadata") or {}
        browser_result = metadata.get("browser_result") or {}
        self._probe.probe_error = str(
            browser_result.get("error") or result.get("error") or "Browser probe returned not-ok."
        )
        self._probe.missing_dependency = (
            "Tauri desktop application with embedded WebView2 running and connected "
            "to the Python bridge, OR the KRYTH Browser extension connected via MCP."
        )
        return self._probe


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def record_bridge_info() -> tuple[str | None, list[str]]:
    """Record bridge version + available skills. Does NOT require a browser."""
    bridge_version = None
    skills: list[str] = []
    try:
        import subprocess

        completed = subprocess.run(
            [sys.executable, "-m", "kryth.bridge", "--describe"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(ROOT),
        )
        if completed.returncode == 0:
            data = json.loads(completed.stdout)
            bridge_version = data.get("serviceVersion")
    except Exception:
        pass
    try:
        from config.config import Config as _Config
        from tools.skills.loader import SkillLoader

        loader = SkillLoader(_Config(cwd=str(ROOT)))
        skills = sorted(loader.discover(force=True).keys())
    except Exception:
        pass
    return bridge_version, skills


# -- live capture steps ----------------------------------------------------


def _browser_result(result: dict[str, Any]) -> dict[str, Any]:
    metadata = result.get("metadata") or {}
    inner = metadata.get("browser_result")
    return inner if isinstance(inner, dict) else {}


def wait_for_ready(connector: BrowserConnector, timeout: float = READY_TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Poll the live page until `document.readyState` is `complete`."""
    deadline = time.monotonic() + timeout
    last_state = "unknown"
    while time.monotonic() < deadline:
        res = connector.execute_action("read_state", {})
        state = str(_browser_result(res).get("ready_state") or "")
        if state:
            last_state = state
        if res.get("ok") and state in {"complete", "interactive"}:
            return True, state
        time.sleep(0.25)
    return False, last_state or "timeout"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def capture_viewport(
    connector: BrowserConnector,
    case_id: str,
    pass_name: str,
    page_url: str,
    viewport: str,
    width: int,
    height: int,
    out_dir: Path,
) -> ViewportEvidence:
    """Run steps 2-8 for one viewport. Never invents a result."""
    evidence = ViewportEvidence(viewport=viewport, width=width, height=height)
    shot_path = out_dir / f"{case_id}_{pass_name}_{viewport}.png"

    def log(message: str) -> None:
        evidence.log.append(f"[{time.strftime('%H:%M:%S')}] {message}")

    # Step 2: size the pane to the exact CSS viewport, then navigate.
    bounds = connector.execute_action(
        "resize_viewport", {"viewport_width": width, "viewport_height": height}
    )
    if not bounds.get("ok"):
        log(f"resize_viewport failed: {bounds.get('error')}")
    nav = connector.execute_action("navigate", {"url": page_url})
    if not nav.get("ok"):
        evidence.screenshot = ScreenshotRecord(
            viewport=viewport,
            width=width,
            height=height,
            blocker=f"navigate failed: {nav.get('error') or 'unknown error'}",
        )
        log(f"navigate failed: {nav.get('error')}")
        return evidence

    ready, ready_state = wait_for_ready(connector)
    evidence.ready_state = ready_state
    log(f"readyState={ready_state} ready={ready}")
    if not ready:
        evidence.screenshot = ScreenshotRecord(
            viewport=viewport,
            width=width,
            height=height,
            blocker=f"page never reached readyState complete (last={ready_state})",
        )
        return evidence

    # Step 3: live computed styles.
    styles = connector.execute_action("get_computed_styles", {})
    computed_report = None
    if styles.get("ok"):
        metadata = styles.get("metadata") or {}
        report_dict = metadata.get("computed_styles")
        computed_report = parse_computed_styles(report_dict) if report_dict else None
        if computed_report is not None:
            evidence.element_count = computed_report.collected_count
            evidence.computed_style_issues = list(computed_report.issues)
            style_path = out_dir / f"{case_id}_{pass_name}_{viewport}_computed_styles.json"
            _write_json(style_path, computed_report.to_dict())
            evidence.computed_style_path = str(style_path)
            log(f"computed styles: {computed_report.collected_count} elements")
        payload = metadata.get("visual_payload")
        if isinstance(payload, dict):
            payload_path = out_dir / f"{case_id}_{pass_name}_{viewport}_visual_payload.json"
            _write_json(payload_path, payload)
            evidence.visual_payload_path = str(payload_path)
    else:
        log(f"get_computed_styles failed: {styles.get('error')}")

    # Step 4-5: DOM audit + visual quality on live data.
    audit_script = build_dom_audit_script()
    evaluated = connector.execute_action("evaluate", {"script": build_eval_wrapper(audit_script)})
    dom_payload: dict[str, Any] = {}
    if evaluated.get("ok"):
        raw_text = _browser_result(evaluated).get("text")
        try:
            dom_payload = json.loads(raw_text) if isinstance(raw_text, str) and raw_text else {}
        except json.JSONDecodeError:
            dom_payload = {}
    dom_findings = audit_dom_payload(dom_payload) if audit_dom_payload else []
    evidence.dom_audit = {
        "findings": [asdict(f) for f in dom_findings],
        "payload": dom_payload,
        "evaluated_at": _iso_now(),
    }

    if computed_report is not None and evaluate_visual_quality is not None:
        visual_payload = to_visual_payload(computed_report) if to_visual_payload else {}
        visual_payload.update(
            {
                "scroll_width": dom_payload.get("scroll_width"),
                "inner_width": dom_payload.get("inner_width"),
            }
        )
        for finding in evaluate_visual_quality(visual_payload):
            evidence.visual_findings.append(
                FindingRecord(
                    code=finding.code,
                    message=finding.message,
                    element=finding.element,
                    severity=finding.severity,
                )
            )

    # Step 6: real PNG capture with a verified viewport size.
    capture = connector.execute_action(
        "capture_screenshot", {"expected_width": width, "expected_height": height}
    )
    browser_result = _browser_result(capture)
    shot = ScreenshotRecord(viewport=viewport, width=width, height=height)
    if not capture.get("ok"):
        shot.blocker = f"capture failed: {browser_result.get('error') or capture.get('error')}"
        evidence.screenshot = shot
        log(shot.blocker)
        return evidence

    produced = browser_result.get("screenshot_path")
    shot.captured = bool(produced)
    shot.png_width = browser_result.get("screenshot_width")
    shot.png_height = browser_result.get("screenshot_height")
    shot.png_bytes = browser_result.get("screenshot_bytes")
    shot.capture_timestamp_ms = browser_result.get("capture_timestamp_ms")
    shot.device_pixel_ratio = browser_result.get("device_pixel_ratio")
    shot.live_viewport = {
        "width": browser_result.get("viewport_width") or 0,
        "height": browser_result.get("viewport_height") or 0,
    }
    if not produced:
        shot.blocker = "capture returned no PNG path"
        evidence.screenshot = shot
        log(shot.blocker)
        return evidence

    # Step 7: validate the PNG (independent of what the shell reported).
    if assert_writable_artifact is not None:
        assert_writable_artifact(shot_path, BASELINE_DIR, pass_name)
    shot_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        Path(str(produced)).replace(shot_path)
    except OSError as exc:
        shot.problems.append(f"could not move capture into the artifact directory: {exc}")
        shot_path.write_bytes(Path(str(produced)).read_bytes())
    shot.path = str(shot_path)

    verification = verify_screenshot_file(
        shot_path,
        expected_width=width,
        expected_height=height,
        device_pixel_ratio=float(shot.device_pixel_ratio or 1.0),
    )
    shot.png_width = verification.width
    shot.png_height = verification.height
    shot.png_bytes = verification.byte_length
    shot.sha256 = verification.sha256
    shot.image_stats = verification.stats.to_dict() if verification.stats else None
    shot.problems.extend(verification.problems)
    shot.verified = verification.ok
    evidence.screenshot = shot
    log(
        f"capture {verification.width}x{verification.height}px verified={verification.ok}"
        + (f" problems={verification.problems}" if verification.problems else "")
    )

    # Step 8: structured findings per viewport.
    _write_json(
        out_dir / f"{case_id}_{pass_name}_{viewport}_evidence.json",
        {
            "viewport": viewport,
            "requested": {"width": width, "height": height},
            "ready_state": evidence.ready_state,
            "computed_styles_path": evidence.computed_style_path,
            "computed_style_issues": evidence.computed_style_issues,
            "element_count": evidence.element_count,
            "dom_audit": evidence.dom_audit,
            "visual_findings": [asdict(f) for f in evidence.visual_findings],
            "screenshot": asdict(shot),
            "captured_at": _iso_now(),
        },
    )
    return evidence


def build_eval_wrapper(script: str) -> str:
    """Wrap a DOM-audit expression so the `evaluate` action returns its value."""
    body = script.strip()
    if body.startswith("return"):
        return body
    return f"return ({body});"


def case_html_path(case_id: str, pass_name: str) -> Path | None:
    """Find the generated HTML for a case, if one exists."""
    base = BASELINE_DIR if pass_name == "baseline" else REFINED_DIR
    for candidate in (base / f"{case_id}.html", base / case_id / "index.html", base / "index.html"):
        if candidate.exists():
            return candidate
    return None


def run_case(
    case_id: str,
    name: str,
    prompt_path: str,
    pass_name: str,
    out_dir: Path,
    probe: BrowserProbe,
    connector: BrowserConnector | None = None,
) -> CaseResult:
    """Execute one benchmark case for one pass."""
    result = CaseResult(case_id=case_id, name=name, prompt_path=prompt_path, status="blocked")
    t0 = time.perf_counter()
    result.log(f"Starting {pass_name} pass for case '{case_id}'")

    bridge_version, skills = record_bridge_info()
    result.bridge_version = bridge_version
    result.skills = skills
    result.log(f"bridge_version={bridge_version} skills={len(skills)}")

    if not probe.connected:
        result.blocker = probe.connect_error or "browser dispatcher not wired"
    elif not probe.probe_ok:
        result.blocker = probe.probe_error or "browser probe failed"

    html_path = case_html_path(case_id, pass_name)
    if result.blocker:
        result.log("BLOCKED: " + result.blocker)
    elif html_path is None:
        result.blocker = "no generated HTML for this case and pass"
        result.log("BLOCKED: " + result.blocker)
    elif connector is None:
        result.blocker = "no browser connector available for capture"
        result.log("BLOCKED: " + result.blocker)
    else:
        result.generated_source_path = str(html_path)
        with SiteServer(html_path.parent) as server:
            page_url = server.url_for(html_path.name)
            result.log(f"serving {html_path.name} at {page_url}")
            for viewport, width, height in VIEWPORTS:
                evidence = capture_viewport(
                    connector, case_id, pass_name, page_url, viewport, width, height, out_dir
                )
                result.evidence.append(evidence)
        verified = [
            e for e in result.evidence if e.screenshot is not None and e.screenshot.verified
        ]
        captured = [e for e in result.evidence if e.screenshot is not None and e.screenshot.captured]
        result.log(f"captured {len(captured)}/3, verified {len(verified)}/3")
        if len(verified) == len(VIEWPORTS):
            result.status = "executed"
        else:
            result.status = "blocked"
            failures = [
                f"{e.viewport}: {e.screenshot.blocker or '; '.join(e.screenshot.problems)}"
                for e in result.evidence
                if e.screenshot is not None and not e.screenshot.verified
            ]
            result.blocker = "unverified captures: " + " | ".join(failures) if failures else (
                "not all viewports were captured"
            )

    result.duration_seconds = round(time.perf_counter() - t0, 3)
    result.log(f"Finished {pass_name} pass for '{case_id}' -> {result.status}")
    return result


def write_results(results: dict[str, Any]) -> None:
    RESULTS_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")


def run_all(pass_name: str, probe: BrowserProbe, connector: BrowserConnector | None) -> dict[str, Any]:
    """Run every benchmark case for one pass. Returns serializable results."""
    out_dir = BASELINE_DIR if pass_name == "baseline" else REFINED_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    case_meta = {
        "saas_landing": "Premium SaaS landing page",
        "devtool_dashboard": "Developer tool dashboard",
        "dev_portfolio": "Premium developer portfolio",
    }

    case_results = []
    for case_id in CASE_IDS:
        prompt_path = str(CASES_DIR / f"{case_id}.md")
        res = run_case(
            case_id, case_meta[case_id], prompt_path, pass_name, out_dir, probe, connector
        )
        case_results.append(asdict(res))

    bridge_version, skills = record_bridge_info()
    summary = {
        "pass": pass_name,
        "generated_at": _iso_now(),
        "bridge_version": bridge_version,
        "skills_available": len(skills),
        "browser_available": probe.probe_ok,
        "blocker": probe.probe_error or probe.connect_error,
        "missing_dependency": probe.missing_dependency,
        "cases": case_results,
    }
    write_results(summary)
    return summary


def run_both_passes() -> dict[str, Any]:
    """Run baseline (Pass A) and refined (Pass B) passes."""
    config = Config(cwd=str(ROOT)) if Config is not None else None
    connector = BrowserConnector(config) if config is not None else None
    probe = BrowserProbe()
    if connector is not None:
        connector.connect()
        probe = connector.probe()

    baseline = run_all("baseline", probe, connector)
    refined = run_all("refined", probe, connector)
    combined = {
        "generated_at": _iso_now(),
        "bridge_version": baseline["bridge_version"],
        "skills_available": baseline["skills_available"],
        "browser_available": probe.probe_ok,
        "blocker": probe.probe_error or probe.connect_error,
        "missing_dependency": probe.missing_dependency,
        "startup_instructions": (
            "Start the Tauri desktop app (apps/desktop/, `rtk npm run tauri:dev`) so a "
            "WebView2 preview channel answers browser_action_request, then re-run: "
            "`rtk python benchmarks/ui_quality/benchmark_harness.py both`."
        ),
        "baseline": baseline,
        "refined": refined,
    }
    write_results(combined)
    return combined


if __name__ == "__main__":
    pass_name = sys.argv[1] if len(sys.argv) > 1 else "both"
    if pass_name == "both":
        out = run_both_passes()
    else:
        cfg = Config(cwd=str(ROOT)) if Config is not None else None
        conn = BrowserConnector(cfg) if cfg is not None else None
        prb = BrowserProbe()
        if conn is not None:
            conn.connect()
            prb = conn.probe()
        out = run_all(pass_name, prb, conn)
    print(json.dumps(out, indent=2))
