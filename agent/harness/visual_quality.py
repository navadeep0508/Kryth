"""Concrete visual quality evaluation for rendered pages.

Pure, unit-testable checks that operate on a DOM/payload produced by the
browser audit. Returns concrete findings (codes + messages) rather than a
single subjective score, so each defect can be acted on and re-checked.

Checks:
- color contrast against WCAG 2.1 thresholds (normal / large text), using
  alpha-composited effective colours over the ancestor background stack
- typography scale adherence against the project token scale
- spacing-grid adherence (4px base grid)

No browser is required to evaluate; the checker consumes a payload dict of
computed styles. A companion :func:`build_visual_audit_script` gathers that
payload from a live page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# WCAG 2.1 contrast thresholds.
WCAG_AA_NORMAL = 4.5
WCAG_AA_LARGE = 3.0
WCAG_AAA_NORMAL = 7.0
WCAG_AAA_LARGE = 4.5

# Large-text thresholds (CSS px).
LARGE_TEXT_PX = 18.0
LARGE_BOLD_PX = 14.0

# 4px spacing grid base.
SPACING_GRID_PX = 4.0
# Tolerance for anti-aliased / fractional computed values.
PX_TOLERANCE = 0.75

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6,8})$")
_RGB_RE = re.compile(
    r"rgba?\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)(?:\s*,\s*(\d+(?:\.\d+)?)\s*)?\)",
    re.I,
)


@dataclass(frozen=True)
class VisualFinding:
    """A single concrete visual-quality defect."""

    code: str
    message: str
    element: str | None = None
    severity: str = "warning"  # warning | error


def _to_0_1(value: float, is_255: bool) -> float:
    return value / 255.0 if is_255 else value / 100.0


def parse_color(css: str) -> tuple[float, float, float, float] | None:
    """Parse a CSS color into linear-light sRGB (0..1) plus alpha.

    Supports hex (#rgb/#rgba/#rrggbb/#rrggbbaa) and rgb()/rgba(). Returns
    None for unparseable or transparent/currentColor so callers skip instead
    of crashing. Browser computed styles typically return `rgba(r, g, b, a)`.
    """
    if css is None:
        return None
    s = css.strip()
    if not s or s.lower() in {"transparent", "currentcolor", "inherit", "initial", "unset"}:
        return None

    m = _HEX_RE.match(s)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            h += "ff"
        try:
            r = int(h[0:2], 16)
            g = int(h[2:4], 16)
            b = int(h[4:6], 16)
            a = int(h[6:8], 16)
        except ValueError:
            return None
        return (_to_0_1(r, True), _to_0_1(g, True), _to_0_1(b, True), a / 255.0)

    m = _RGB_RE.match(s)
    if m:
        try:
            r = float(m.group(1))
            g = float(m.group(2))
            b = float(m.group(3))
            a = float(m.group(4)) if m.group(4) is not None else 1.0
        except ValueError:
            return None
        is_255 = r <= 255 and g <= 255 and b <= 255
        return (_to_0_1(r, is_255), _to_0_1(g, is_255), _to_0_1(b, is_255), min(max(a, 0.0), 1.0))

    return None


# The browser canvas is white unless the page paints it. Every background
# stack is composited down to this base, so a transparent element is judged
# against what the user actually sees, not against alpha 0.
CANVAS_BASE_RGBA: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)

# CSS that cannot be reduced to one flat colour. A contrast ratio computed
# from these would be invented, so the element is reported as unsupported.
UNSUPPORTED_BACKGROUND_TOKENS = (
    "gradient(",
    "url(",
    "image-set(",
    "-webkit-image-set(",
    "cross-fade(",
    "element(",
    "paint(",
)


def _linear(channel: float) -> float:
    return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4


def relative_luminance(r: float, g: float, b: float) -> float:
    """Relative luminance of linear-light sRGB (0..1)."""
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def contrast_ratio(fg: tuple[float, float, float, float], bg: tuple[float, float, float, float]) -> float:
    """WCAG contrast ratio (1..21). Lighter luminance is the numerator."""
    lum_fg = relative_luminance(*fg[:3])
    lum_bg = relative_luminance(*bg[:3])
    lighter = max(lum_fg, lum_bg)
    darker = min(lum_fg, lum_bg)
    return (lighter + 0.05) / (darker + 0.05)


def composite_over(
    fg: tuple[float, float, float, float],
    bg: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    """Source-over composite of `fg` on an opaque `bg`. Returns opaque RGBA."""
    alpha = min(max(fg[3], 0.0), 1.0)
    return (
        fg[0] * alpha + bg[0] * (1.0 - alpha),
        fg[1] * alpha + bg[1] * (1.0 - alpha),
        fg[2] * alpha + bg[2] * (1.0 - alpha),
        1.0,
    )


def parse_background_layer(css: str | None) -> tuple[float, float, float, float] | None:
    """Parse one background layer, where fully transparent is a valid value."""
    if css is None:
        return None
    text = str(css).strip()
    if not text:
        return None
    if text.lower() in {"transparent", "none", "currentcolor", "inherit", "initial", "unset"}:
        return (0.0, 0.0, 0.0, 0.0)
    if any(token in text.lower() for token in UNSUPPORTED_BACKGROUND_TOKENS):
        return None
    return parse_color(text)


@dataclass(frozen=True)
class BackgroundResolution:
    """Effective opaque background of one element, or why it is unknown."""

    color: tuple[float, float, float, float] | None
    status: str = "resolved"  # resolved | unsupported
    reason: str = ""
    layers_used: int = 0


@dataclass(frozen=True)
class ContrastResult:
    """Outcome of one contrast evaluation."""

    status: str  # pass | fail | unsupported | no-data
    ratio: float | None = None
    threshold: float | None = None
    foreground: tuple[float, float, float, float] | None = None
    background: tuple[float, float, float, float] | None = None
    reason: str = ""


def _rgb_to_hex(color: tuple[float, float, float, float]) -> str:
    channels = [max(0, min(255, round(value * 255))) for value in color[:3]]
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def resolve_effective_background(
    background_layers: Any,
    background_images: Any = None,
    base: tuple[float, float, float, float] = CANVAS_BASE_RGBA,
) -> BackgroundResolution:
    """Composite a background stack (outermost first) down to one opaque colour.

    A single string is treated as one layer, so legacy callers still work.
    Gradients, images and unparseable values are reported as unsupported: a
    number invented for them would not be a measurement.
    """
    if not background_layers:
        layers: list[Any] = []
    elif isinstance(background_layers, str):
        layers = [background_layers]
    else:
        layers = list(background_layers)

    if isinstance(background_images, str):
        images = [background_images]
    elif background_images:
        images = list(background_images)
    else:
        images = []

    for image in images:
        if image is None:
            continue
        text = str(image).strip()
        if text and text.lower() != "none":
            return BackgroundResolution(
                None,
                "unsupported",
                f"background-image {text[:60]!r} cannot be composited to one colour",
            )

    color = base
    used = 0
    for layer in layers:
        if layer is None:
            continue
        text = str(layer).strip()
        if not text:
            continue
        if any(token in text.lower() for token in UNSUPPORTED_BACKGROUND_TOKENS):
            return BackgroundResolution(
                None,
                "unsupported",
                f"background {text[:60]!r} is not a flat colour",
            )
        parsed = parse_background_layer(text)
        if parsed is None:
            return BackgroundResolution(
                None,
                "unsupported",
                f"background colour {text[:40]!r} could not be parsed",
            )
        color = composite_over(parsed, color)
        used += 1
    return BackgroundResolution(color, "resolved", "", used)


def evaluate_contrast_result(
    fg_color: str | None,
    bg_color: str | None = None,
    font_size_px: float | None = None,
    font_weight: str | int | None = None,
    ancestor_backgrounds: Any = None,
    background_images: Any = None,
) -> ContrastResult:
    """Measure WCAG contrast on the effective rendered colours.

    Returns an explicit status so callers never treat "could not measure" as
    "passes": ``no-data`` (the payload has no background) is separate from
    ``unsupported`` (CSS that has no single effective colour).
    """
    if fg_color is None:
        return ContrastResult("no-data", reason="foreground colour is missing")
    fg = parse_color(fg_color)
    if fg is None:
        return ContrastResult(
            "unsupported",
            reason=f"foreground colour {str(fg_color)[:40]!r} is not a plain colour",
        )

    if not bg_color and not ancestor_backgrounds:
        return ContrastResult("no-data", reason="background colour is missing")

    layers: list[Any] = []
    if ancestor_backgrounds:
        layers.extend(
            [ancestor_backgrounds] if isinstance(ancestor_backgrounds, str) else list(ancestor_backgrounds)
        )
    if bg_color:
        layers.append(bg_color)

    resolved = resolve_effective_background(layers, background_images)
    if resolved.status != "resolved" or resolved.color is None:
        return ContrastResult("unsupported", reason=resolved.reason)

    bg = resolved.color
    effective_fg = composite_over(fg, bg)
    ratio = contrast_ratio(effective_fg, bg)
    large = _is_large_text(font_size_px, font_weight)
    threshold = WCAG_AA_LARGE if large else WCAG_AA_NORMAL
    status = "pass" if ratio >= threshold else "fail"
    return ContrastResult(status, ratio, threshold, effective_fg, bg, resolved.reason)


def _is_large_text(font_size_px: float | None, font_weight: str | int | None) -> bool:
    if font_size_px is None:
        return False
    weight = 400
    if isinstance(font_weight, (int, float)):
        weight = int(font_weight)
    elif isinstance(font_weight, str):
        w = font_weight.strip().lower()
        if w.isdigit():
            weight = int(w)
        elif w in {"bold", "bolder"}:
            weight = 700
        elif w in {"normal", ""}:
            weight = 400
    if font_size_px >= LARGE_TEXT_PX:
        return True
    if font_size_px >= LARGE_BOLD_PX and weight >= 700:
        return True
    return False


def contrast_grade(ratio: float | None) -> str:
    """Normal-text WCAG grade for a contrast ratio (informational only)."""
    if ratio is None:
        return "uncheckable"
    if ratio >= WCAG_AAA_NORMAL:
        return "AAA"
    if ratio >= WCAG_AA_NORMAL:
        return "AA"
    return "fail"


def evaluate_contrast(
    fg_color: str | None,
    bg_color: str | None = None,
    font_size_px: float | None = None,
    font_weight: str | int | None = None,
    element: str | None = None,
    ancestor_backgrounds: Any = None,
    background_images: Any = None,
) -> VisualFinding | None:
    """Return a finding when the effective colours fail WCAG AA.

    Foreground alpha is composited over the resolved background, and the
    background stack (ancestors plus the element) is composited outermost
    first, so a translucent tint is measured as the colour the user sees.

    Unmeasurable elements are reported, not passed: ``contrast-unsupported``
    for gradients/images and ``contrast-unverifiable`` for an unparseable
    colour. ``None`` means the payload carried no background data at all.
    """
    result = evaluate_contrast_result(
        fg_color,
        bg_color,
        font_size_px,
        font_weight,
        ancestor_backgrounds=ancestor_backgrounds,
        background_images=background_images,
    )
    if result.status == "no-data":
        return None
    if result.status == "unsupported":
        return VisualFinding(
            code="contrast-unsupported",
            message=f"Contrast not evaluated: {result.reason}. No ratio is reported.",
            element=element,
            severity="warning",
        )
    if result.status == "pass":
        return None
    large = _is_large_text(font_size_px, font_weight)
    size_note = "large text" if large else "normal text"
    ratio = result.ratio or 0.0
    foreground = _rgb_to_hex(result.foreground or (0, 0, 0, 1))
    background = _rgb_to_hex(result.background or (0, 0, 0, 1))
    return VisualFinding(
        code="contrast-fail",
        message=(
            f"Contrast {ratio:.2f}:1 below WCAG AA {result.threshold}:1 for {size_note}. "
            f"Effective foreground {foreground}, effective background {background}."
        ),
        element=element,
        severity="error",
    )


def rem_to_px(value: str | float | int | None, root_font_px: float = 16.0) -> float | None:
    """Convert a CSS length to pixels.

    Understands ``px`` and ``rem``. ``rem`` uses the browser root font size
    (16px by default), not an assumed body size. Returns None for values that
    are not a length (``auto``, ``normal``, percentages).
    """
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().lower()
    if not text:
        return None
    try:
        if text.endswith("rem"):
            return float(text[:-3].strip()) * root_font_px
        if text.endswith("px"):
            return float(text[:-2].strip())
    except ValueError:
        return None
    return None


# Heading sizes above the UI scale. The desktop token scale stops at 20px
# because it styles application chrome; a marketing page is allowed a display
# scale. These values are documented, checked exceptions, not silent passes.
KRYTH_DISPLAY_SCALE_PX: tuple[float, ...] = (24.0, 32.0, 40.0, 48.0, 56.0, 64.0)
HEADING_TAGS = frozenset({"h1", "h2"})


@dataclass(frozen=True)
class TypeTokens:
    """Typography tokens read from a CSS token file."""

    sizes: tuple[float, ...]
    weights: tuple[int, ...] = ()
    leading: tuple[float, ...] = ()
    root_font_px: float = 16.0
    display_sizes: tuple[float, ...] = KRYTH_DISPLAY_SCALE_PX

    def all_allowed_sizes(self) -> tuple[float, ...]:
        return tuple(sorted(set(self.sizes) | set(self.display_sizes)))


def parse_type_tokens(css_text: str, root_font_px: float = 16.0) -> TypeTokens:
    """Extract the typography scale from a CSS token file.

    Reads ``--text-*`` sizes, ``--weight-*`` values, and ``--leading-*``
    multipliers. ``rem`` sizes are converted with the browser root font size.
    """
    sizes: set[float] = set()
    weights: set[int] = set()
    leading: set[float] = set()
    for raw_name, raw_value in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", css_text or ""):
        name = raw_name.strip().lower()
        value = raw_value.strip()
        if name.startswith("--text-"):
            px = rem_to_px(value, root_font_px)
            if px is not None:
                sizes.add(round(px, 3))
        elif name.startswith("--weight-"):
            try:
                weights.add(int(float(value)))
            except ValueError:
                continue
        elif name.startswith("--leading-"):
            try:
                leading.add(float(value))
            except ValueError:
                continue
    return TypeTokens(
        sizes=tuple(sorted(sizes)),
        weights=tuple(sorted(weights)),
        leading=tuple(sorted(leading)),
        root_font_px=root_font_px,
    )


def is_icon_glyph(text: Any) -> bool:
    """True for short symbol text (stars, arrows, bullets) used as an icon.

    Icon glyphs are shapes, not type: flagging them as off-scale typography is
    a false positive.
    """
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if not stripped or len(stripped) > 2:
        return False
    return not any(ch.isalnum() for ch in stripped)


@dataclass
class TypographyAudit:
    """Token-aware typography classification for one page."""

    token_matches: list[dict[str, Any]] = field(default_factory=list)
    heading_exceptions: list[dict[str, Any]] = field(default_factory=list)
    icon_glyphs: list[dict[str, Any]] = field(default_factory=list)
    violations: list[dict[str, Any]] = field(default_factory=list)
    weight_deviations: list[dict[str, Any]] = field(default_factory=list)
    token_sizes: tuple[float, ...] = ()
    display_scale: tuple[float, ...] = ()

    @property
    def violation_findings(self) -> list[VisualFinding]:
        return [
            VisualFinding(
                code="typography-off-scale",
                message=str(item["message"]),
                element=item.get("element"),
                severity="warning",
            )
            for item in self.violations
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "token_sizes": list(self.token_sizes),
            "display_scale": list(self.display_scale),
            "token_matches": self.token_matches,
            "heading_exceptions": self.heading_exceptions,
            "icon_glyphs": self.icon_glyphs,
            "violations": self.violations,
            "weight_deviations": self.weight_deviations,
        }


def classify_typography(
    elements: list[dict[str, Any]],
    tokens: TypeTokens | None = None,
    tolerance: float = PX_TOLERANCE,
) -> TypographyAudit:
    """Classify each element's font size against the real token scale.

    Buckets, in order of precedence:
    * icon glyph - symbol text, not typography;
    * token match - size is a token;
    * heading exception - h1/h2 on the documented display scale;
    * violation - any other off-scale size.

    Weights outside the weight tokens are recorded separately as deviations.
    """
    resolved = tokens or TypeTokens(sizes=(10.0, 11.0, 12.0, 13.0, 14.0, 16.0, 20.0))
    audit = TypographyAudit(
        token_sizes=resolved.sizes,
        display_scale=resolved.display_sizes,
    )
    for element in elements:
        if not isinstance(element, dict):
            continue
        label = str(element.get("element") or element.get("tag") or "element")
        tag = str(element.get("tag") or "").lower()
        size = element.get("font_size_px")
        text = element.get("text")
        if is_icon_glyph(text):
            audit.icon_glyphs.append(
                {"element": label, "text": str(text).strip(), "font_size_px": size}
            )
            continue
        if not isinstance(size, (int, float)) or isinstance(size, bool):
            continue
        size = float(size)
        record = {"element": label, "font_size_px": size, "text": text}
        if any(abs(size - key) <= tolerance for key in resolved.sizes):
            audit.token_matches.append(record)
        elif tag in HEADING_TAGS and any(
            abs(size - key) <= tolerance for key in resolved.display_sizes
        ):
            audit.heading_exceptions.append(record)
        else:
            nearest = min(
                resolved.all_allowed_sizes() or (size,), key=lambda key: abs(size - key)
            )
            audit.violations.append(
                {
                    **record,
                    "message": (
                        f"Font size {size}px is not on the type scale "
                        f"{tuple(sorted(set(resolved.sizes) | set(resolved.display_sizes)))}px "
                        f"(nearest {nearest}px) and is not a heading display size."
                    ),
                }
            )
        weight = element.get("font_weight")
        if resolved.weights and weight is not None:
            try:
                weight_value = int(float(weight))
            except (TypeError, ValueError):
                weight_value = None
            if weight_value is not None and weight_value not in resolved.weights:
                audit.weight_deviations.append(
                    {"element": label, "font_weight": weight_value}
                )
    return audit


def evaluate_typography(
    font_size_px: float | None,
    scale_px: tuple[float, ...] = (10, 11, 12, 13, 14, 16, 20),
    tolerance: float = PX_TOLERANCE,
    element: str | None = None,
) -> VisualFinding | None:
    """Return a finding when a font size is not on the project type scale."""
    if font_size_px is None:
        return None
    for token in scale_px:
        if abs(font_size_px - token) <= tolerance:
            return None
    return VisualFinding(
        code="typography-off-scale",
        message=f"Font size {font_size_px}px is not on the type scale {scale_px}px.",
        element=element,
        severity="warning",
    )


def evaluate_spacing(
    value_px: float | None,
    grid_px: float = SPACING_GRID_PX,
    tolerance: float = PX_TOLERANCE,
    element: str | None = None,
    property_name: str | None = None,
) -> VisualFinding | None:
    """Return a finding when a spacing value is not a multiple of the grid."""
    if value_px is None:
        return None
    nearest = round(value_px / grid_px) * grid_px
    if abs(value_px - nearest) <= tolerance:
        return None
    name = property_name or "spacing"
    return VisualFinding(
        code="spacing-off-grid",
        message=f"{name} {value_px}px is not a multiple of the {grid_px}px grid (nearest {nearest}px).",
        element=element,
        severity="warning",
    )


def evaluate_visual_quality(payload: dict[str, Any], tokens: dict[str, Any] | None = None) -> list[VisualFinding]:
    """Aggregate concrete visual findings from a page audit payload.

    ``payload`` may include ``computed`` (list of element style dicts) as
    produced by :func:`build_visual_audit_script`, plus the legacy
    horizontal-overflow fields understood by :func:`audit_dom_payload`.
    """
    tokens = tokens or {}
    scale = tuple(tokens.get("type_scale", (10, 11, 12, 13, 14, 16, 20)))
    display_scale = tuple(tokens.get("display_scale", ()))
    heading_tags = frozenset(tokens.get("heading_tags", ()))
    grid = float(tokens.get("spacing_grid_px", SPACING_GRID_PX))

    findings: list[VisualFinding] = []

    computed = payload.get("computed")
    if isinstance(computed, list):
        for item in computed:
            if not isinstance(item, dict):
                continue
            element = item.get("element") or item.get("tag") or "element"
            fg = item.get("color")
            bg = item.get("background_color") or item.get("background-color")
            size = item.get("font_size_px")
            weight = item.get("font_weight")

            f = evaluate_contrast(
                fg,
                bg,
                size,
                weight,
                element=str(element),
                ancestor_backgrounds=item.get("background_stack"),
                background_images=item.get("background_image_stack"),
            )
            if f is not None:
                findings.append(f)

            tag = str(item.get("tag") or "").lower()
            if is_icon_glyph(item.get("text")):
                pass  # icon glyph, not typography
            elif (
                display_scale
                and tag in heading_tags
                and isinstance(size, (int, float))
                and any(abs(float(size) - key) <= PX_TOLERANCE for key in display_scale)
            ):
                pass  # documented heading display size
            else:
                f = evaluate_typography(size, scale, element=str(element))
                if f is not None:
                    findings.append(f)

            for prop in ("margin", "padding", "gap"):
                val = item.get(prop)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    f = evaluate_spacing(val, grid, element=str(element), property_name=prop)
                    if f is not None:
                        findings.append(f)

    # Legacy overflow check (kept self-contained; mirrors audit_dom_payload).
    scroll_width = payload.get("scroll_width")
    inner_width = payload.get("inner_width")
    if (
        isinstance(scroll_width, (int, float))
        and not isinstance(scroll_width, bool)
        and isinstance(inner_width, (int, float))
        and not isinstance(inner_width, bool)
        and inner_width >= 200
        and scroll_width > inner_width + 1
    ):
        findings.append(
            VisualFinding(
                code="horizontal-overflow",
                message=f"Page scrolls horizontally (scrollWidth={int(scroll_width)} > innerWidth={int(inner_width)}).",
                severity="error",
            )
        )

    return findings


__all__ = [
    "VisualFinding",
    "WCAG_AA_NORMAL",
    "WCAG_AA_LARGE",
    "parse_color",
    "relative_luminance",
    "contrast_ratio",
    "contrast_grade",
    "evaluate_contrast",
    "evaluate_contrast_result",
    "resolve_effective_background",
    "parse_background_layer",
    "composite_over",
    "ContrastResult",
    "BackgroundResolution",
    "CANVAS_BASE_RGBA",
    "evaluate_typography",
    "evaluate_spacing",
    "evaluate_visual_quality",
    "build_visual_audit_script",
    "build_computed_styles_script",
    "TypeTokens",
    "TypographyAudit",
    "KRYTH_DISPLAY_SCALE_PX",
    "parse_type_tokens",
    "classify_typography",
    "is_icon_glyph",
    "rem_to_px",
]


def build_computed_styles_script(max_elements: int = 80) -> str:
    """JavaScript that reads live computed styles from rendered elements.

    Designed for KRYTH's existing `evaluate` bridge action: the script is an
    IIFE that *returns* a JSON-serialisable object, which the bridge JSON-strings
    back to the caller. Every value comes from `getComputedStyle` and
    `getBoundingClientRect` on the live page, never from HTML source.

    The payload matches `agent.harness.visual_capture.parse_computed_styles`.
    """
    cap = max(1, int(max_elements))
    return (
        "return (() => {\n"
        f"  const MAX_ELEMENTS = {cap};\n"
        r"""  const TEXTY = 'h1,h2,h3,h4,h5,h6,p,a,button,label,input,span,li,header,nav,main,footer,section,article,aside,div';
  const px = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : null; };
  const side = (s, name) => ({
    top: px(s[name + 'Top']),
    right: px(s[name + 'Right']),
    bottom: px(s[name + 'Bottom']),
    left: px(s[name + 'Left'])
  });
  const label = (el) => {
    const parts = [];
    let node = el;
    let depth = 0;
    while (node && node.nodeType === 1 && depth < 4) {
      let part = node.tagName.toLowerCase();
      if (node.id) { part += '#' + node.id; }
      else if (node.classList && node.classList.length) { part += '.' + node.classList[0]; }
      parts.unshift(part);
      node = node.parentElement;
      depth += 1;
    }
    return parts.join(' > ');
  };
  // Ancestor background stack, outermost first, so contrast can be measured
  // on the colour actually painted behind this element.
  const backgroundStack = (el) => {
    const chain = [];
    let node = el.parentElement;
    while (node) { chain.unshift(node); node = node.parentElement; }
    const layers = [];
    const images = [];
    for (const ancestor of chain) {
      const a = window.getComputedStyle(ancestor);
      layers.push(a.backgroundColor || '');
      if (a.backgroundImage && a.backgroundImage !== 'none') images.push(a.backgroundImage);
    }
    return { layers, images };
  };
  const elements = [];
  const nodes = document.querySelectorAll(TEXTY);
  for (const el of nodes) {
    if (elements.length >= MAX_ELEMENTS) break;
    const rect = el.getBoundingClientRect();
    if (!rect || rect.width < 1 || rect.height < 1) continue;
    const s = window.getComputedStyle(el);
    if (!s || s.visibility === 'hidden' || s.display === 'none' || s.opacity === '0') continue;
    const text = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    const tag = el.tagName.toLowerCase();
    if (!text && ['a', 'button', 'label', 'input', 'li'].indexOf(tag) === -1) continue;
    elements.push({
      selector: label(el),
      tag: tag,
      text: text,
      font_family: s.fontFamily || '',
      font_size_px: px(s.fontSize),
      font_weight: s.fontWeight || '',
      line_height: s.lineHeight || '',
      line_height_px: s.lineHeight === 'normal' ? null : px(s.lineHeight),
      letter_spacing: s.letterSpacing || '',
      color: s.color || '',
      background_color: s.backgroundColor || '',
      background_stack: backgroundStack(el).layers,
      background_image_stack: backgroundStack(el).images,
      padding: side(s, 'padding'),
      margin: side(s, 'margin'),
      gap: px(s.rowGap) !== null ? px(s.rowGap) : px(s.gap),
      width: rect.width,
      height: rect.height,
      rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      display: s.display || '',
      position: s.position || '',
      flex_direction: s.flexDirection || null,
      flex_wrap: s.flexWrap || null,
      justify_content: s.justifyContent || null,
      align_items: s.alignItems || null,
      grid_template_columns: s.gridTemplateColumns || null,
      overflow_x: s.overflowX || '',
      overflow_y: s.overflowY || '',
      border_radius: s.borderRadius || '',
      box_shadow: s.boxShadow || 'none'
    });
  }
  const de = document.documentElement;
  const body = document.body;
  return {
    url: location.href,
    title: document.title || '',
    ready_state: document.readyState || '',
    collected_at_ms: Date.now(),
    viewport: {
      inner_width: window.innerWidth || 0,
      inner_height: window.innerHeight || 0,
      device_pixel_ratio: window.devicePixelRatio || 1,
      scroll_x: window.scrollX || 0,
      scroll_y: window.scrollY || 0
    },
    document: {
      scroll_width: Math.max(de ? de.scrollWidth : 0, body ? body.scrollWidth : 0),
      scroll_height: Math.max(de ? de.scrollHeight : 0, body ? body.scrollHeight : 0),
      client_width: de ? de.clientWidth : 0,
      client_height: de ? de.clientHeight : 0
    },
    element_count: nodes.length,
    collected_count: elements.length,
    elements: elements
  };
})();"""
    )


def build_visual_audit_script() -> str:
    """JavaScript that gathers computed styles for text-bearing elements.

    Returns an object the bridge can JSON-round-trip: ``computed`` (per-element
    styles), ``scroll_width``, ``inner_width``. Bounded to the first 60
    elements to keep planner prompts small.
    """
    return """(() => {
      const scale = null;
      const els = document.querySelectorAll('h1,h2,h3,h4,h5,h6,p,button,a,input,label,span');
      const computed = [];
      for (let i = 0; i < Math.min(els.length, 60); i++) {
        const el = els[i];
        if (!el.textContent || !el.textContent.trim()) continue;
        const s = window.getComputedStyle(el);
        const txt = el.textContent.trim().slice(0, 60);
        const layers = [];
        let node = el.parentElement;
        while (node) { layers.unshift(window.getComputedStyle(node).backgroundColor || ''); node = node.parentElement; }
        computed.push({
          element: (el.tagName || '').toLowerCase(),
          text: txt,
          color: s.color || '',
          background_color: s.backgroundColor || '',
          background_stack: layers,
          font_size_px: parseFloat(s.fontSize || '0') || null,
          font_weight: s.fontWeight || '',
          line_height: s.lineHeight || '',
          margin: parseFloat(s.margin || '0') || null,
          padding: parseFloat(s.padding || '0') || null,
          gap: null,
        });
      }
      return {
        computed,
        scroll_width: Math.max(document.documentElement.scrollWidth, document.body ? document.body.scrollWidth : 0),
        inner_width: window.innerWidth || 0,
      };
    })()"""
