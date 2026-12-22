"""Tests for real screenshot capture and live computed-style verification.

Phase 2.8. These tests exercise the verification and parsing functions and the
tool wiring with mocks. The browser itself is NOT mocked as a pass: every test
here asserts a rejection, a parse result, or a typed failure. End-to-end
capture must run against the real WebView2 runtime.
"""

from __future__ import annotations

import asyncio
import json
import struct
import zlib
from pathlib import Path

import pytest

from agent.harness.visual_capture import (
    CaptureValidationError,
    assert_writable_artifact,
    check_viewport,
    image_statistics,
    parse_computed_styles,
    read_png_info,
    to_visual_payload,
    verify_screenshot_file,
)
from agent.harness.visual_quality import build_computed_styles_script
from config.config import Config
from tools.base import ToolInvocation
from tools.browser.webview_tool import InternalBrowserTool


# -- PNG fixtures ---------------------------------------------------------


def _png_bytes(width: int, height: int, pixel: callable | None = None) -> bytes:
    """Build a valid 8-bit RGBA PNG without Pillow."""

    def default_pixel(x: int, y: int) -> tuple[int, int, int, int]:
        return (10, 20, 30, 255)

    paint = pixel or default_pixel
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type: none
        for x in range(width):
            raw.extend(paint(x, y))

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + tag
            + body
            + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def _solid_png(width: int = 400, height: int = 300) -> bytes:
    return _png_bytes(width, height, lambda x, y: (128, 128, 128, 255))


def _patterned_png(width: int = 144, height: int = 90) -> bytes:
    return _png_bytes(
        width,
        height,
        lambda x, y: (x * 7 % 256, y * 11 % 256, (x + y) % 256, 255),
    )


@pytest.fixture()
def png_file(tmp_path: Path) -> Path:
    path = tmp_path / "shot.png"
    path.write_bytes(_patterned_png())
    return path


# -- PNG validation -------------------------------------------------------


def test_read_png_info_reads_real_dimensions():
    info = read_png_info(_patterned_png(1440, 900))
    assert (info.width, info.height) == (1440, 900)
    assert info.bit_depth == 8
    assert info.color_type == 6
    assert len(info.sha256) == 64


def test_read_png_info_rejects_empty_payload():
    with pytest.raises(CaptureValidationError) as exc:
        read_png_info(b"")
    assert "empty" in str(exc.value).lower()


def test_read_png_info_rejects_dom_text_masquerading_as_png():
    fake = b"<html><body>snapshot text, not an image</body></html>" * 10
    with pytest.raises(CaptureValidationError) as exc:
        read_png_info(fake)
    assert "signature" in str(exc.value).lower()


def test_read_png_info_rejects_truncated_png():
    data = _patterned_png()[:20]
    with pytest.raises(CaptureValidationError):
        read_png_info(data)


def test_read_png_info_rejects_zero_dimension_png():
    data = bytearray(_patterned_png())
    data[16:20] = struct.pack(">I", 0)
    with pytest.raises(CaptureValidationError) as exc:
        read_png_info(bytes(data))
    assert "empty image" in str(exc.value).lower()


# -- blank / content checks ----------------------------------------------


def test_image_statistics_flags_solid_colour_as_blank():
    stats = image_statistics(_solid_png())
    assert stats.checked
    assert stats.blank


def test_image_statistics_accepts_patterned_render():
    stats = image_statistics(_patterned_png())
    assert stats.checked
    assert not stats.blank
    assert stats.unique_luminance_levels > 1


def test_verify_screenshot_rejects_blank_file(tmp_path: Path):
    path = tmp_path / "blank.png"
    path.write_bytes(_solid_png())
    result = verify_screenshot_file(path, 144, 90)
    assert not result.ok
    assert any("blank" in problem.lower() for problem in result.problems)


def test_verify_screenshot_rejects_empty_file(tmp_path: Path):
    path = tmp_path / "empty.png"
    path.write_bytes(b"")
    result = verify_screenshot_file(path, 1440, 900)
    assert not result.ok
    assert any("empty" in problem.lower() for problem in result.problems)


def test_verify_screenshot_rejects_missing_file(tmp_path: Path):
    result = verify_screenshot_file(tmp_path / "nope.png", 1440, 900)
    assert not result.ok
    assert any("does not exist" in problem for problem in result.problems)


def test_verify_screenshot_reports_sha_and_size(png_file: Path):
    result = verify_screenshot_file(png_file, 144, 90)
    assert result.ok, result.problems
    assert (result.width, result.height) == (144, 90)
    assert result.byte_length > 0
    assert result.sha256


# -- dimensions / viewport mismatch --------------------------------------


def test_verify_screenshot_dimension_mismatch_is_reported(png_file: Path):
    result = verify_screenshot_file(png_file, 1440, 900)
    assert not result.ok
    assert any("expects" in problem for problem in result.problems)


def test_verify_screenshot_applies_device_pixel_ratio(tmp_path: Path):
    path = tmp_path / "hires.png"
    path.write_bytes(_patterned_png(180, 112))
    result = verify_screenshot_file(path, 144, 90, device_pixel_ratio=1.25)
    assert result.ok, result.problems


def test_check_viewport_accepts_exact_and_one_pixel_jitter():
    assert check_viewport(1440, 900, 1440, 900) == []
    assert check_viewport(1440, 900, 1441, 899) == []


def test_check_viewport_reports_mismatch():
    problems = check_viewport(390, 844, 1440, 900)
    assert len(problems) == 2
    assert "width mismatch" in problems[0]
    assert "height mismatch" in problems[1]


def test_check_viewport_reports_missing_live_size():
    problems = check_viewport(768, 1024, None, None)
    assert problems and "unavailable" in problems[0]


# -- computed style parsing ---------------------------------------------


def _element(**overrides) -> dict:
    base = {
        "selector": "main > h1",
        "tag": "h1",
        "text": "Deploy faster",
        "font_family": "Inter, sans-serif",
        "font_size_px": 48.0,
        "font_weight": "800",
        "line_height": "57.6px",
        "line_height_px": 57.6,
        "color": "rgb(241, 245, 249)",
        "background_color": "rgba(0, 0, 0, 0)",
        "padding": {"top": 0.0, "right": 0.0, "bottom": 0.0, "left": 0.0},
        "margin": {"top": 16.0, "right": 0.0, "bottom": 16.0, "left": 0.0},
        "gap": None,
        "width": 640.0,
        "height": 96.0,
        "rect": {"x": 0.0, "y": 0.0, "width": 640.0, "height": 96.0},
        "display": "block",
        "overflow_x": "visible",
        "overflow_y": "visible",
    }
    base.update(overrides)
    return base


def _payload(elements: list[dict], **overrides) -> dict:
    payload = {
        "url": "http://127.0.0.1:8080/saas_landing.html",
        "title": "KRYTH Deploy",
        "ready_state": "complete",
        "viewport": {
            "inner_width": 1440,
            "inner_height": 900,
            "device_pixel_ratio": 1,
            "scroll_x": 0,
            "scroll_y": 0,
        },
        "document": {"scroll_width": 1440, "scroll_height": 3200},
        "element_count": len(elements),
        "collected_count": len(elements),
        "elements": elements,
    }
    payload.update(overrides)
    return payload


def test_parse_computed_styles_accepts_live_payload():
    report = parse_computed_styles(json.dumps(_payload([_element()])))
    assert report.ok, report.issues
    assert report.collected_count == 1
    assert report.viewport["inner_width"] == 1440


def test_parse_computed_styles_rejects_empty_string():
    report = parse_computed_styles("")
    assert not report.ok
    assert any("empty payload" in issue for issue in report.issues)


def test_parse_computed_styles_rejects_invalid_json():
    report = parse_computed_styles("{not json")
    assert not report.ok
    assert any("parse-error" in issue for issue in report.issues)


def test_parse_computed_styles_reports_missing_dom_elements():
    report = parse_computed_styles(json.dumps(_payload([])))
    assert not report.ok
    assert any("no-elements" in issue for issue in report.issues)


def test_parse_computed_styles_reports_missing_element_fields():
    element = _element()
    element.pop("font_family")
    element.pop("selector")
    report = parse_computed_styles(json.dumps(_payload([element])))
    assert any("missing-element-field" in issue for issue in report.issues)


def test_parse_computed_styles_rejects_invalid_css_values():
    element = _element(font_size_px=float("nan"), color="not-a-colour", margin={"top": -8.0})
    report = parse_computed_styles(json.dumps(_payload([element])))
    assert any("invalid-value" in issue for issue in report.issues)
    joined = " ".join(report.issues)
    assert "font_size_px" in joined
    assert "color" in joined
    assert "negative" in joined


def test_parse_computed_styles_rejects_bad_viewport():
    payload = _payload([_element()])
    payload["viewport"] = {"inner_width": 0, "inner_height": 0}
    report = parse_computed_styles(payload)
    assert any("invalid-viewport" in issue for issue in report.issues)


def test_to_visual_payload_feeds_visual_quality():
    report = parse_computed_styles(_payload([_element(color="rgb(1, 1, 1)", background_color="#ffffff")]))
    visual = to_visual_payload(report)
    assert visual["inner_width"] == 1440
    assert visual["scroll_width"] == 1440
    assert visual["computed"][0]["margin"] == 16.0
    assert visual["computed"][0]["color"] == "rgb(1, 1, 1)"


def test_computed_style_script_returns_a_value_and_reads_live_layout():
    script = build_computed_styles_script()
    assert script.lstrip().startswith("return (() =>")
    assert "getComputedStyle" in script
    assert "getBoundingClientRect" in script
    assert "devicePixelRatio" in script
    assert "gridTemplateColumns" in script
    assert "overflowX" in script
    assert "scrollWidth" in script


# -- artifact immutability -----------------------------------------------


def test_baseline_artifacts_are_immutable(tmp_path: Path):
    baseline = tmp_path / "baseline"
    baseline.mkdir()
    existing = baseline / "saas_landing_baseline_desktop.png"
    existing.write_bytes(b"old evidence")
    with pytest.raises(CaptureValidationError):
        assert_writable_artifact(existing, baseline, "baseline")
    # A refined pass and a new path are both allowed.
    assert_writable_artifact(tmp_path / "refined" / "x.png", baseline, "refined")
    assert_writable_artifact(baseline / "new.png", baseline, "baseline")


# -- tool wiring (mocked dispatcher) -------------------------------------


def _run(coro):
    return asyncio.run(coro)


def test_capture_screenshot_action_returns_real_path_metadata():
    async def run():
        tool = InternalBrowserTool(Config())
        calls: list[tuple[str, dict]] = []

        async def dispatch(action: str, params: dict) -> dict:
            calls.append((action, params))
            return {
                "ok": True,
                "tab_id": "tab-1",
                "url": "http://127.0.0.1:8080/saas_landing.html",
                "text": "captured",
                "screenshot_path": "/tmp/kryth-captures/capture-tab-1-x.png",
                "screenshot_width": 1440,
                "screenshot_height": 900,
                "screenshot_bytes": 240000,
                "capture_timestamp_ms": 1700000000000,
                "viewport_width": 1440,
                "viewport_height": 900,
                "device_pixel_ratio": 1.0,
                "ready_state": "complete",
            }

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "capture_screenshot",
                    "expected_width": 1440,
                    "expected_height": 900,
                },
                cwd=Path.cwd(),
            )
        )
        assert res.success, res.error
        action, params = calls[-1]
        assert action == "capture_screenshot"
        assert params["expected_width"] == 1440
        assert params["expected_height"] == 900
        assert res.metadata["screenshot_path"].endswith(".png")
        assert res.metadata["screenshot_width"] == 1440
        assert res.metadata["capture_timestamp_ms"] == 1700000000000
        assert "Real screenshot" in res.output

    _run(run())


def test_capture_screenshot_viewport_mismatch_is_a_failure():
    async def run():
        tool = InternalBrowserTool(Config())

        async def dispatch(action: str, params: dict) -> dict:
            return {
                "ok": False,
                "outcome": "not_dispatched",
                "error": "Viewport mismatch: expected 390x844, live viewport is 1440x900.",
            }

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "capture_screenshot",
                    "expected_width": 390,
                    "expected_height": 844,
                },
                cwd=Path.cwd(),
            )
        )
        assert not res.success
        assert "Viewport mismatch" in (res.error or "")
        assert not res.metadata.get("screenshot_path")

    _run(run())


def test_capture_screenshot_timeout_is_reported_honestly():
    async def run():
        tool = InternalBrowserTool(Config())

        async def dispatch(action: str, params: dict) -> dict:
            return {
                "ok": False,
                "error": "Screenshot capture timed out after 10s: WebView2 did not answer "
                "Page.captureScreenshot.",
            }

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(params={"action": "capture_screenshot"}, cwd=Path.cwd())
        )
        assert not res.success
        assert "timed out" in (res.error or "").lower()
        assert "screenshot_path" not in res.metadata

    _run(run())


def test_capture_screenshot_browser_disconnection_is_unavailable():
    async def run():
        tool = InternalBrowserTool(Config())

        async def dispatch(action: str, params: dict) -> dict:
            raise RuntimeError("browser websocket closed")

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(params={"action": "capture_screenshot"}, cwd=Path.cwd())
        )
        assert not res.success
        assert res.metadata.get("browser_unavailable") is True
        assert "browser connection failed" in (res.error or "")

    _run(run())


def test_screenshot_without_dispatcher_is_unavailable():
    async def run():
        tool = InternalBrowserTool(Config())
        res = await tool.execute(
            ToolInvocation(params={"action": "capture_screenshot"}, cwd=Path.cwd())
        )
        assert not res.success
        assert res.metadata.get("browser_unavailable") is True

    _run(run())


def test_get_computed_styles_dispatches_evaluate_with_live_script():
    async def run():
        tool = InternalBrowserTool(Config())
        calls: list[tuple[str, dict]] = []

        async def dispatch(action: str, params: dict) -> dict:
            calls.append((action, params))
            payload = _payload([_element()])
            return {
                "ok": True,
                "url": payload["url"],
                "text": json.dumps(payload),
            }

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(params={"action": "get_computed_styles"}, cwd=Path.cwd())
        )
        assert res.success, res.error
        action, params = calls[-1]
        assert action == "evaluate"
        assert "getComputedStyle" in params["script"]
        computed = res.metadata["computed_styles"]
        assert computed["collected_count"] == 1
        assert res.metadata["visual_payload"]["inner_width"] == 1440

    _run(run())


def test_get_computed_styles_fails_when_page_returns_no_elements():
    async def run():
        tool = InternalBrowserTool(Config())

        async def dispatch(action: str, params: dict) -> dict:
            return {"ok": True, "text": json.dumps(_payload([]))}

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(params={"action": "get_computed_styles"}, cwd=Path.cwd())
        )
        assert not res.success
        assert "no-elements" in (res.error or "")

    _run(run())


def test_resize_viewport_requires_both_dimensions():
    async def run():
        tool = InternalBrowserTool(Config())

        async def dispatch(action: str, params: dict) -> dict:
            return {"ok": True, "text": "resized"}

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(
                params={"action": "resize_viewport", "viewport_width": 1440},
                cwd=Path.cwd(),
            )
        )
        assert not res.success
        assert "viewport_height" in (res.error or "")

    _run(run())


def test_resize_viewport_sends_exact_css_dimensions():
    async def run():
        tool = InternalBrowserTool(Config())
        calls: list[tuple[str, dict]] = []

        async def dispatch(action: str, params: dict) -> dict:
            calls.append((action, params))
            return {"ok": True, "text": "resized"}

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "resize_viewport",
                    "viewport_width": 390,
                    "viewport_height": 844,
                },
                cwd=Path.cwd(),
            )
        )
        assert res.success, res.error
        assert calls[-1] == (
            "resize_viewport",
            {"width": 390.0, "height": 844.0},
        )

    _run(run())
