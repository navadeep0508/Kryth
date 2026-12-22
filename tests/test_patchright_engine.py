"""Real headless Chromium tests for the Patchright managed browser engine."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path

import pytest

pytest.importorskip("patchright")

from tools.browser.patchright_engine import (
    BrowserConfig,
    BrowserErrorCode,
    PatchrightBrowserEngine,
)


def _make_engine(tmp_path: Path, **overrides) -> PatchrightBrowserEngine:
    upload_root = tmp_path / "uploads"
    upload_root.mkdir(exist_ok=True)
    downloads = tmp_path / "downloads"
    downloads.mkdir(exist_ok=True)
    config = BrowserConfig(
        headless=True,
        viewport_width=1024,
        viewport_height=700,
        timeout_ms=10_000,
        navigation_timeout_ms=20_000,
        allowed_upload_roots=[upload_root],
        downloads_dir=downloads,
        frame_fps=10.0,
        frame_max_queue=2,
        **overrides,
    )
    return PatchrightBrowserEngine(config)


def _fixture_page(tmp_path: Path) -> Path:
    page = tmp_path / "fixture.html"
    page.write_text(
        """<!doctype html>
<html><head><title>KRYTH Fixture</title></head>
<body>
  <h1 id="title">Fixture Page</h1>
  <input id="search" type="text" placeholder="Search docs" />
  <button id="go" onclick="document.getElementById('out').textContent = 'clicked:' + document.getElementById('search').value">Go</button>
  <p id="out"></p>
  <input id="files" type="file" multiple />
  <p id="uploaded"></p>
  <a id="dl" download="report.txt" href="data:text/plain,KRYTH-DOWNLOAD-OK">Download report</a>
  <script>
    document.getElementById('files').addEventListener('change', () => {
      document.getElementById('uploaded').textContent =
        Array.from(document.getElementById('files').files).map((f) => f.name + ':' + f.size).join(',');
    });
  </script>
</body></html>
""",
        encoding="utf-8",
    )
    return page


def test_launch_navigation_tabs_dom_and_frames(tmp_path: Path):
    fixture = _fixture_page(tmp_path)

    async def scenario():
        engine = _make_engine(tmp_path)
        try:
            start = await engine.start()
            assert start["launched"] is True

            tab1 = await engine.execute("new_tab", {"url": fixture.as_uri()}, request_id="r1")
            assert tab1["ok"] is True, tab1
            tab_id = tab1["result"]["tab"]["tab_id"]
            assert tab1["result"]["tab"]["title"] == "KRYTH Fixture"
            assert tab1["result"]["tab"]["url"].startswith("file://")

            # Browser process and context are reused across tabs.
            tab2 = await engine.execute("new_tab", {"url": "about:blank"}, request_id="r2")
            assert tab2["ok"] is True
            tabs = await engine.execute("list_tabs", {}, request_id="r3")
            assert len(tabs["result"]["tabs"]) == 2
            assert tabs["result"]["active_tab_id"] == tab2["result"]["tab"]["tab_id"]

            switched = await engine.execute("switch_tab", {"tab_id": tab_id})
            assert switched["result"]["active_tab_id"] == tab_id

            snapshot = await engine.execute("snapshot", {"tab_id": tab_id})
            assert snapshot["ok"] is True
            refs = {element["ref"] for element in snapshot["result"]["elements"]}
            assert "@e1" in refs
            assert any("Search docs" in line for line in snapshot["result"]["lines"])

            typed = await engine.execute("type", {"tab_id": tab_id, "selector": "#search", "text": "hello"})
            assert typed["ok"] is True, typed
            clicked = await engine.execute("click", {"tab_id": tab_id, "selector": "#go"})
            assert clicked["ok"] is True, clicked
            evaluated = await engine.execute(
                "evaluate", {"tab_id": tab_id, "script": "document.getElementById('out').textContent"}
            )
            assert evaluated["result"]["value"] == "clicked:hello"

            # Screenshot + JPEG frame capture.
            shot = await engine.execute("screenshot", {"tab_id": tab_id})
            assert shot["ok"] is True
            assert shot["result"]["mime"] == "image/png"
            assert base64.b64decode(shot["result"]["data_base64"])[:8] == b"\x89PNG\r\n\x1a\n"
            frame = await engine.execute("frame", {"tab_id": tab_id, "quality": 55})
            assert frame["ok"] is True
            assert frame["result"]["mime"] == "image/jpeg"
            assert frame["result"]["width"] == 1024
            assert frame["result"]["bytes"] > 0

            # Bounded frame streaming to a React-style consumer.
            received: list[dict] = []

            async def on_frame(f: dict) -> None:
                received.append(f)
                await asyncio.sleep(0)

            stream = await engine.start_frames(on_frame)
            assert stream["streaming"] is True
            await asyncio.sleep(0.6)
            engine.pause_frames()
            paused_count = len(received)
            await asyncio.sleep(0.35)
            assert len(received) == paused_count
            stopped = await engine.stop_frames()
            assert stopped["streaming"] is False
            assert stopped["captured"] >= 2
            assert len(received) >= 2

            # Navigation back/forward/reload.
            await engine.execute("navigate", {"tab_id": tab_id, "url": "about:blank"})
            await engine.execute("back", {"tab_id": tab_id})
            after_back = await engine.execute("evaluate", {"tab_id": tab_id, "script": "location.href"})
            assert after_back["result"]["value"].startswith("file://")
            await engine.execute("forward", {"tab_id": tab_id})
            after_forward = await engine.execute("evaluate", {"tab_id": tab_id, "script": "location.href"})
            assert after_forward["result"]["value"] == "about:blank"
            reloaded = await engine.execute("reload", {"tab_id": tab_id})
            assert reloaded["ok"] is True

            closed = await engine.execute("close_tab", {"tab_id": tab_id})
            assert closed["result"]["closed_tab_id"] == tab_id
            remaining = await engine.execute("list_tabs", {})
            assert len(remaining["result"]["tabs"]) == 1
        finally:
            await engine.shutdown()

    asyncio.run(scenario())


def test_file_upload_and_download(tmp_path: Path):
    fixture = _fixture_page(tmp_path)
    upload_root = tmp_path / "uploads"
    upload_root.mkdir(exist_ok=True)
    first = upload_root / "notes.txt"
    first.write_text("hello upload", encoding="utf-8")
    second = upload_root / "data.bin"
    second.write_bytes(b"\x00\x01\x02\x03")

    async def scenario():
        engine = _make_engine(tmp_path)
        try:
            opened = await engine.execute("new_tab", {"url": fixture.as_uri()})
            tab_id = opened["result"]["tab"]["tab_id"]

            result = await engine.execute(
                "upload_files",
                {"tab_id": tab_id, "selector": "#files", "paths": [str(first), str(second)]},
            )
            assert result["ok"] is True, result
            assert result["result"]["count"] == 2
            assert [f["name"] for f in result["result"]["files"]] == ["notes.txt", "data.bin"]
            uploaded_text = await engine.execute(
                "evaluate", {"tab_id": tab_id, "script": "document.getElementById('uploaded').textContent"}
            )
            assert uploaded_text["result"]["value"] == "notes.txt:12,data.bin:4"

            download = await engine.execute("download", {"tab_id": tab_id, "selector": "#dl"})
            assert download["ok"] is True, download
            saved = Path(download["result"]["path"])
            assert saved.is_file()
            assert saved.read_text(encoding="utf-8") == "KRYTH-DOWNLOAD-OK"
            assert download["result"]["filename"] == "report.txt"

            # Paths outside the authorized roots are rejected with a structured error.
            outside = tmp_path / "secret.txt"
            outside.write_text("no", encoding="utf-8")
            rejected = await engine.execute(
                "upload_files",
                {"tab_id": tab_id, "selector": "#files", "paths": [str(outside)]},
                request_id="upload-denied",
            )
            assert rejected["ok"] is False
            assert rejected["error_code"] == BrowserErrorCode.UPLOAD_PATH_NOT_ALLOWED
            assert rejected["request_id"] == "upload-denied"
            assert rejected["recoverable"] is False

            missing = await engine.execute(
                "upload_files",
                {"tab_id": tab_id, "selector": "#files", "paths": [str(upload_root / "missing.txt")]},
            )
            assert missing["ok"] is False
            assert missing["error_code"] == BrowserErrorCode.UPLOAD_FILE_NOT_FOUND

            missing_selector = await engine.execute(
                "upload_files",
                {"tab_id": tab_id, "selector": "#does-not-exist", "paths": [str(first)], "timeout_ms": 400},
            )
            assert missing_selector["ok"] is False
            assert missing_selector["error_code"] in {
                BrowserErrorCode.ACTION_TIMEOUT,
                BrowserErrorCode.UPLOAD_FAILED,
            }
        finally:
            await engine.shutdown()

    asyncio.run(scenario())


def test_error_shapes_and_shutdown_cleanup(tmp_path: Path):
    async def scenario():
        engine = _make_engine(tmp_path)
        try:
            # Before launch, tab actions fail with a structured not-launched error.
            early = await engine.execute("navigate", {"url": "about:blank"}, request_id="early")
            assert early["ok"] is False
            assert early["error_code"] == BrowserErrorCode.NOT_LAUNCHED
            assert early["request_id"] == "early"
            assert early["recoverable"] is True

            await engine.start()
            bad_url = await engine.execute("navigate", {"url": "javascript:alert(1)"}, request_id="bad-url")
            assert bad_url["ok"] is False
            assert bad_url["error_code"] == BrowserErrorCode.INVALID_URL
            assert bad_url["message"]

            unknown = await engine.execute("explode", {})
            assert unknown["ok"] is False
            assert unknown["error_code"] == BrowserErrorCode.ACTION_NOT_ALLOWED

            no_tab = await engine.execute("snapshot", {})
            assert no_tab["ok"] is False
            assert no_tab["error_code"] == BrowserErrorCode.NO_ACTIVE_TAB

            status = await engine.execute("status", {})
            assert status["result"]["launched"] is True
        finally:
            await engine.shutdown()

        # After shutdown the engine is cleanly closed and can be started again.
        assert engine.lifecycle.launched is False
        again = await engine.start()
        assert again["launched"] is True
        await engine.shutdown()
        assert engine.lifecycle.launched is False

    asyncio.run(scenario())


def test_dom_inspection_and_point_selection(tmp_path: Path):
    fixture = _fixture_page(tmp_path)

    async def scenario():
        engine = _make_engine(tmp_path)
        try:
            opened = await engine.execute("new_tab", {"url": fixture.as_uri()})
            tab_id = opened["result"]["tab"]["tab_id"]

            page_info = await engine.execute("inspect_page", {"tab_id": tab_id})
            assert page_info["ok"] is True
            assert page_info["result"]["metadata"]["title"] == "KRYTH Fixture"

            element = await engine.execute("inspect_element", {"tab_id": tab_id, "selector": "#go"})
            assert element["ok"] is True
            assert element["result"]["details"]["tag"] == "button"
            assert element["result"]["details"]["id"] == "go"

            selected = await engine.execute(
                "inspect_point",
                {
                    "tab_id": tab_id,
                    "x": 10,
                    "y": 10,
                    "frame_width": 1024,
                    "frame_height": 700,
                    "viewport_width": 1024,
                    "viewport_height": 700,
                },
            )
            assert selected["ok"] is True
            assert selected["result"]["found"] is True
            assert selected["result"]["details"]["tag"] in {"html", "body", "h1", "button", "p", "input"}

            cleared = await engine.execute("clear_highlight", {"tab_id": tab_id})
            assert cleared["ok"] is True
        finally:
            await engine.shutdown()

    asyncio.run(scenario())
