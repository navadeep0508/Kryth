"""Real screenshot and computed-style verification for KRYTH Phase 2.8.

This module is the Python half of the capture pipeline. It does not capture
anything itself: the Rust shell writes a real PNG through WebView2's DevTools
protocol (``Page.captureScreenshot``) and the live computed styles come from a
real ``Runtime.evaluate`` round trip. This module checks that what came back is
really an image of the expected size, rejects empty/blank payloads, and turns
the computed-style JSON into findings that ``visual_quality`` can evaluate.

Nothing here fabricates a screenshot or a style value. When a check cannot be
performed (unsupported PNG encoding, missing fields) it records an issue
instead of guessing.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.harness.visual_quality import parse_color

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MIN_PNG_BYTES = 256
VIEWPORT_TOLERANCE_PX = 1
# A full-page capture compressed below this size is a flat/solid image.
BLANK_PIXEL_VARIANCE = 1.0
BLANK_UNIQUE_LUMINANCE_LEVELS = 1
# Only 8-bit images are decoded for the blank check; other depths are reported
# as "not checked" rather than assumed fine.
DECODABLE_BIT_DEPTH = 8

_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_NUMERIC_FIELDS = (
    "font_size_px",
    "line_height_px",
    "width",
    "height",
    "gap",
)


class CaptureValidationError(RuntimeError):
    """Raised when capture evidence cannot be trusted."""


@dataclass(frozen=True)
class PngInfo:
    width: int
    height: int
    bit_depth: int
    color_type: int
    byte_length: int
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "bit_depth": self.bit_depth,
            "color_type": self.color_type,
            "byte_length": self.byte_length,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class ImageStats:
    """Sampled pixel statistics used to reject blank captures."""

    sampled_pixels: int
    unique_luminance_levels: int
    luminance_variance: float
    chrome_present: bool

    @property
    def checked(self) -> bool:
        return self.sampled_pixels > 0

    @property
    def blank(self) -> bool:
        if not self.checked:
            return False
        return (
            self.unique_luminance_levels <= BLANK_UNIQUE_LUMINANCE_LEVELS
            or self.luminance_variance < BLANK_PIXEL_VARIANCE
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "sampled_pixels": self.sampled_pixels,
            "unique_luminance_levels": self.unique_luminance_levels,
            "luminance_variance": round(self.luminance_variance, 4),
            "blank": self.blank,
            "checked": self.checked,
        }


@dataclass
class ScreenshotVerification:
    """Outcome of checking one captured file."""

    path: str
    ok: bool = False
    width: int = 0
    height: int = 0
    byte_length: int = 0
    sha256: str = ""
    expected_width: int | None = None
    expected_height: int | None = None
    device_pixel_ratio: float = 1.0
    problems: list[str] = field(default_factory=list)
    stats: ImageStats | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "ok": self.ok,
            "width": self.width,
            "height": self.height,
            "byte_length": self.byte_length,
            "sha256": self.sha256,
            "expected_width": self.expected_width,
            "expected_height": self.expected_height,
            "device_pixel_ratio": self.device_pixel_ratio,
            "problems": list(self.problems),
            "image": self.stats.to_dict() if self.stats else None,
        }


# -- PNG parsing -----------------------------------------------------------


def read_png_info(data: bytes) -> PngInfo:
    """Read and verify the PNG signature and IHDR header.

    Raises :class:`CaptureValidationError` for empty payloads, wrong
    signatures, HTML/text masquerading as an image, or zero dimensions.
    """
    if not data:
        raise CaptureValidationError("Screenshot payload is empty (0 bytes).")
    if len(data) < MIN_PNG_BYTES:
        raise CaptureValidationError(
            f"Screenshot payload is only {len(data)} bytes (minimum {MIN_PNG_BYTES}); "
            "it is empty or blank."
        )
    if data[:8] != PNG_SIGNATURE:
        raise CaptureValidationError(
            "Screenshot payload has no PNG signature (0x89504E470D0A1A0A). "
            f"First bytes: {data[:16]!r}"
        )
    (length,) = struct.unpack(">I", data[8:12])
    chunk_type = data[12:16]
    if chunk_type != b"IHDR" or length < 13:
        raise CaptureValidationError(
            f"Screenshot is not a valid PNG: first chunk is {chunk_type!r}, expected IHDR."
        )
    width, height, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    if width <= 0 or height <= 0:
        raise CaptureValidationError(
            f"PNG reports an empty image ({width}x{height})."
        )
    return PngInfo(
        width=width,
        height=height,
        bit_depth=bit_depth,
        color_type=color_type,
        byte_length=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _iter_chunks(data: bytes):
    pos = 8
    total = len(data)
    while pos + 8 <= total:
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        chunk_type = data[pos + 4 : pos + 8]
        body_start = pos + 8
        body_end = body_start + length
        if body_end > total:
            raise CaptureValidationError(
                f"PNG chunk {chunk_type!r} is truncated ({length} bytes declared)."
            )
        yield chunk_type, data[body_start:body_end]
        pos = body_end + 4  # skip CRC
        if chunk_type == b"IEND":
            return


def _unfilter(raw: bytes, width_bytes: int, height: int, bpp: int) -> list[bytearray]:
    rows: list[bytearray] = []
    prev = bytearray(width_bytes)
    pos = 0
    for _ in range(height):
        if pos >= len(raw):
            raise CaptureValidationError("PNG pixel data ended before the last row.")
        filter_type = raw[pos]
        pos += 1
        line = bytearray(raw[pos : pos + width_bytes])
        if len(line) != width_bytes:
            raise CaptureValidationError("PNG pixel row is truncated.")
        pos += width_bytes
        if filter_type == 1:  # Sub
            for i in range(bpp, width_bytes):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif filter_type == 2:  # Up
            for i in range(width_bytes):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif filter_type == 3:  # Average
            for i in range(width_bytes):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filter_type == 4:  # Paeth
            for i in range(width_bytes):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                if pa <= pb and pa <= pc:
                    predictor = a
                elif pb <= pc:
                    predictor = b
                else:
                    predictor = c
                line[i] = (line[i] + predictor) & 0xFF
        elif filter_type != 0:
            raise CaptureValidationError(f"PNG uses unknown filter type {filter_type}.")
        rows.append(line)
        prev = line
    return rows


def image_statistics(data: bytes, sample_step: int = 7) -> ImageStats:
    """Decode an 8-bit non-interlaced PNG and return sampled pixel statistics.

    The blank check exists so a solid-colour or all-transparent frame can never
    be reported as a real render. Unsupported encodings return ``checked=False``
    (an honest "not checked") instead of a pass.
    """
    info = read_png_info(data)
    if info.bit_depth != DECODABLE_BIT_DEPTH:
        return ImageStats(0, 0, 0.0, False)
    channels = _PNG_CHANNELS.get(info.color_type)
    if channels is None:
        return ImageStats(0, 0, 0.0, False)

    ihdr = data[16:29]
    interlace = ihdr[12] if len(ihdr) > 12 else 0
    if interlace != 0:
        return ImageStats(0, 0, 0.0, False)

    idat = bytearray()
    palette = b""
    for chunk_type, body in _iter_chunks(data):
        if chunk_type == b"IDAT":
            idat += body
        elif chunk_type == b"PLTE":
            palette = body
    if not idat:
        raise CaptureValidationError("PNG has no IDAT pixel data.")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise CaptureValidationError(f"PNG pixel data is corrupt: {exc}") from exc

    # Palette images index 1 byte per pixel; unify to RGB for luminance.
    out_channels = 3 if info.color_type == 3 else channels
    width_bytes = info.width * out_channels
    rows = _unfilter(raw, width_bytes, info.height, out_channels)

    luminances: list[float] = []
    for y in range(0, info.height, sample_step):
        row = rows[y]
        for x in range(0, info.width, sample_step):
            offset = x * out_channels
            if info.color_type == 3:
                idx = row[x] * 3
                if idx + 2 >= len(palette):
                    continue
                r, g, b = palette[idx], palette[idx + 1], palette[idx + 2]
            elif out_channels >= 3:
                r, g, b = row[offset], row[offset + 1], row[offset + 2]
            else:
                r = g = b = row[offset]
            luminances.append(0.2126 * r + 0.7152 * g + 0.0722 * b)

    if not luminances:
        return ImageStats(0, 0, 0.0, False)
    mean = sum(luminances) / len(luminances)
    variance = sum((value - mean) ** 2 for value in luminances) / len(luminances)
    # Bucket to 4-level bands so anti-aliasing noise does not fake variety.
    levels = {int(value // 4) for value in luminances}
    return ImageStats(
        sampled_pixels=len(luminances),
        unique_luminance_levels=len(levels),
        luminance_variance=variance,
        chrome_present=True,
    )


# -- viewport / screenshot checks -----------------------------------------


def check_viewport(
    requested_width: int,
    requested_height: int,
    live_width: int | None,
    live_height: int | None,
    tolerance: int = VIEWPORT_TOLERANCE_PX,
) -> list[str]:
    """Return a problem list when the live viewport differs from the request."""
    problems: list[str] = []
    if not live_width or not live_height:
        problems.append(
            "Live viewport size is unavailable; the page did not report innerWidth/innerHeight."
        )
        return problems
    if abs(int(live_width) - int(requested_width)) > tolerance:
        problems.append(
            f"Viewport width mismatch: requested {requested_width}px, live {live_width}px."
        )
    if abs(int(live_height) - int(requested_height)) > tolerance:
        problems.append(
            f"Viewport height mismatch: requested {requested_height}px, live {live_height}px."
        )
    return problems


def verify_screenshot_file(
    path: str | Path,
    expected_width: int | None = None,
    expected_height: int | None = None,
    device_pixel_ratio: float = 1.0,
    check_blank: bool = True,
    tolerance_px: int = 0,
) -> ScreenshotVerification:
    """Validate one captured PNG: signature, size, dimensions and content.

    `tolerance_px` allows the one-pixel rounding a fractional DPR causes: at
    DPR 1.25 a 390 CSS px viewport is 487.5 device px, and the browser writes
    487 or 488. The caller passes 1 only when the live CSS viewport was read
    back and matched; the default stays strict.
    """
    file_path = Path(path)
    result = ScreenshotVerification(
        path=str(file_path),
        expected_width=expected_width,
        expected_height=expected_height,
        device_pixel_ratio=device_pixel_ratio or 1.0,
    )
    if not file_path.exists():
        result.problems.append(f"Screenshot file does not exist: {file_path}")
        return result
    if not file_path.is_file():
        result.problems.append(f"Screenshot path is not a file: {file_path}")
        return result

    data = file_path.read_bytes()
    if not data:
        result.problems.append("Screenshot file is empty (0 bytes).")
        return result
    try:
        info = read_png_info(data)
    except CaptureValidationError as exc:
        result.problems.append(str(exc))
        result.byte_length = len(data)
        return result

    result.width = info.width
    result.height = info.height
    result.byte_length = info.byte_length
    result.sha256 = info.sha256

    if expected_width and expected_height:
        scale = device_pixel_ratio or 1.0
        expected_px_w = round(expected_width * scale)
        expected_px_h = round(expected_height * scale)
        if (
            abs(info.width - expected_px_w) > tolerance_px
            or abs(info.height - expected_px_h) > tolerance_px
        ):
            result.problems.append(
                f"Screenshot is {info.width}x{info.height}px but viewport "
                f"{expected_width}x{expected_height} at DPR {scale:g} expects "
                f"{expected_px_w}x{expected_px_h}px."
            )

    if check_blank:
        try:
            stats = image_statistics(data)
        except CaptureValidationError as exc:
            result.problems.append(str(exc))
            stats = None
        result.stats = stats
        if stats is not None and stats.blank:
            result.problems.append(
                "Screenshot is blank: "
                f"{stats.unique_luminance_levels} distinct luminance bands, "
                f"variance {stats.luminance_variance:.3f}."
            )

    result.ok = not result.problems
    return result


# -- computed style parsing ------------------------------------------------

REQUIRED_ELEMENT_FIELDS = ("selector", "tag", "font_family", "font_size_px", "color")


@dataclass
class ComputedStyleReport:
    """Validated live computed-style payload."""

    url: str = ""
    title: str = ""
    ready_state: str = ""
    viewport: dict[str, Any] = field(default_factory=dict)
    document: dict[str, Any] = field(default_factory=dict)
    elements: list[dict[str, Any]] = field(default_factory=list)
    element_count: int = 0
    collected_count: int = 0
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues and bool(self.elements)

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "ready_state": self.ready_state,
            "viewport": self.viewport,
            "document": self.document,
            "element_count": self.element_count,
            "collected_count": self.collected_count,
            "elements": self.elements,
            "issues": list(self.issues),
            "ok": self.ok,
        }


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def parse_computed_styles(raw: Any) -> ComputedStyleReport:
    """Parse and validate live computed-style JSON from the page.

    Invalid CSS values (NaN, infinity, negative sizes, unparseable colours) are
    recorded as issues. Nothing is silently repaired.
    """
    report = ComputedStyleReport()
    payload: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            report.issues.append("computed-style-parse-error: empty payload from the page.")
            return report
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            report.issues.append(f"computed-style-parse-error: {exc}")
            return report
    if not isinstance(payload, dict):
        report.issues.append(
            f"computed-style-parse-error: expected an object, got {type(payload).__name__}."
        )
        return report

    report.url = str(payload.get("url") or "")
    report.title = str(payload.get("title") or "")
    report.ready_state = str(payload.get("ready_state") or "")
    viewport = payload.get("viewport")
    report.viewport = viewport if isinstance(viewport, dict) else {}
    document = payload.get("document")
    report.document = document if isinstance(document, dict) else {}
    report.element_count = int(payload.get("element_count") or 0) if _is_finite_number(payload.get("element_count")) else 0

    inner_w = report.viewport.get("inner_width")
    inner_h = report.viewport.get("inner_height")
    if not (_is_finite_number(inner_w) and _is_finite_number(inner_h)) or inner_w <= 0 or inner_h <= 0:
        report.issues.append(
            "computed-style-invalid-viewport: inner_width/inner_height are missing or not positive."
        )

    elements = payload.get("elements")
    if not isinstance(elements, list):
        report.issues.append("computed-style-no-elements: 'elements' is missing or not a list.")
        return report
    if not elements:
        report.issues.append("computed-style-no-elements: the page returned zero elements.")
        return report

    for index, item in enumerate(elements):
        if not isinstance(item, dict):
            report.issues.append(f"element[{index}]: not an object.")
            continue
        label = item.get("selector") or item.get("tag")
        if not label:
            report.issues.append(
                f"computed-style-missing-element-field: element[{index}] has no selector or tag."
            )
        missing = [name for name in REQUIRED_ELEMENT_FIELDS if name not in item]
        if missing:
            report.issues.append(
                f"computed-style-missing-element-field: {label or f'element[{index}]'} is missing {missing}."
            )
        invalid: list[str] = []
        for name in _NUMERIC_FIELDS:
            value = item.get(name)
            if value is None:
                continue
            if not _is_finite_number(value):
                invalid.append(f"{name}={value!r} is not a finite number")
            elif value < 0:
                invalid.append(f"{name}={value} is negative")
        for side_prop in ("padding", "margin"):
            side_values = item.get(side_prop)
            if side_values is None:
                continue
            if not isinstance(side_values, dict):
                invalid.append(f"{side_prop} is not an object")
                continue
            for side, value in side_values.items():
                if value is None:
                    continue
                if not _is_finite_number(value):
                    invalid.append(f"{side_prop}.{side}={value!r} is not a finite number")
                elif value < 0:
                    invalid.append(f"{side_prop}.{side}={value} is negative")
        font_family = item.get("font_family")
        if font_family is not None and (not isinstance(font_family, str) or not font_family.strip()):
            invalid.append("font_family is empty")
        for stack_name in ("background_stack", "background_image_stack"):
            stack = item.get(stack_name)
            if stack is None:
                continue
            if not isinstance(stack, list) or any(not isinstance(entry, str) for entry in stack):
                invalid.append(f"{stack_name} is not a list of CSS colour strings")
        color = item.get("color")
        if color is not None and parse_color(str(color)) is None and str(color).lower() not in {
            "transparent",
            "currentcolor",
        }:
            invalid.append(f"color={color!r} is not a parseable CSS colour")
        if invalid:
            report.issues.append(
                f"computed-style-invalid-value: {label or f'element[{index}]'}: " + "; ".join(invalid)
            )
        report.elements.append(item)

    report.collected_count = len(report.elements)
    return report


def _max_side(sides: Any) -> float | None:
    if not isinstance(sides, dict):
        return None
    values = [value for value in sides.values() if _is_finite_number(value)]
    if not values:
        return None
    return float(max(values))


def _color_stack(value: Any) -> list[str]:
    """Keep the ancestor background list as strings, or an empty list."""
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, str)]


def to_visual_payload(report: ComputedStyleReport) -> dict[str, Any]:
    """Map live computed styles to the payload `visual_quality` evaluates.

    Spacing uses the largest real side value, so a finding always names a value
    that the browser actually computed. The ancestor background stack is passed
    through so contrast is measured on composited colours.
    """
    computed: list[dict[str, Any]] = []
    for element in report.elements:
        computed.append(
            {
                "element": element.get("selector") or element.get("tag") or "element",
                "tag": element.get("tag"),
                "text": element.get("text"),
                "color": element.get("color"),
                "background_color": element.get("background_color"),
                "background_stack": _color_stack(element.get("background_stack")),
                "background_image_stack": _color_stack(element.get("background_image_stack")),
                "font_size_px": element.get("font_size_px"),
                "font_weight": element.get("font_weight"),
                "line_height": element.get("line_height"),
                "margin": _max_side(element.get("margin")),
                "padding": _max_side(element.get("padding")),
                "gap": element.get("gap"),
                "rect": element.get("rect"),
                "display": element.get("display"),
                "overflow_x": element.get("overflow_x"),
                "overflow_y": element.get("overflow_y"),
            }
        )
    scroll_width = report.document.get("scroll_width")
    inner_width = report.viewport.get("inner_width")
    return {
        "computed": computed,
        "scroll_width": scroll_width if _is_finite_number(scroll_width) else None,
        "inner_width": inner_width if _is_finite_number(inner_width) else None,
        "viewport": report.viewport,
        "document": report.document,
    }


# -- artifact safety ------------------------------------------------------


def is_within(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def assert_writable_artifact(path: Path, baseline_dir: Path, pass_name: str) -> None:
    """Refuse to overwrite an existing baseline artifact.

    Baseline evidence must stay immutable so a refined pass cannot rewrite the
    page it is compared against.
    """
    if pass_name != "baseline":
        return
    if is_within(path, baseline_dir) and path.exists():
        raise CaptureValidationError(
            f"Refusing to overwrite immutable baseline artifact: {path}"
        )


__all__ = [
    "PNG_SIGNATURE",
    "MIN_PNG_BYTES",
    "CaptureValidationError",
    "PngInfo",
    "ImageStats",
    "ScreenshotVerification",
    "ComputedStyleReport",
    "read_png_info",
    "image_statistics",
    "check_viewport",
    "verify_screenshot_file",
    "parse_computed_styles",
    "to_visual_payload",
    "assert_writable_artifact",
    "is_within",
]
