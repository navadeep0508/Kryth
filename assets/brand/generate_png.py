#!/usr/bin/env python3
"""Derive the KRYTH raster logo assets from the official logo artwork.

Sources (checked in next to this script, cropped from the brand board):

  kryth-logo-source.png     emblem artwork (512x430, white background)
  kryth-lockup-source.png   horizontal lockup: emblem + "kryth" wordmark

Outputs:

  assets/brand/kryth-logo.svg               canonical logo file (exact artwork)
  assets/brand/kryth-emblem-transparent.png emblem with the white background keyed out
  assets/brand/kryth-emblem-white.png       white emblem (luminance mask source)
  assets/brand/kryth-emblem-embed.png       320px transparent emblem for base64 embedding
  assets/brand/kryth-emblem-white-embed.png 320px white emblem for base64 embedding
  assets/brand/kryth-icon-source.png        1024x1024 app icon source (input for `tauri icon`)
  assets/brand/kryth-banner.png             1800x600 README banner
  apps/desktop/public/favicon.svg           favicon (transparent emblem)
  apps/desktop/public/favicon-16x16.png
  apps/desktop/public/favicon-32x32.png
  apps/desktop/public/apple-touch-icon.png
  apps/desktop/public/kryth-logo.png        PWA manifest icon (180x180)
  apps/desktop/src/assets/kryth-emblem.svg  sidebar emblem used by KrythNavRail

Usage:

  python assets/brand/generate_png.py     (requires Pillow: python -m pip install Pillow)

The SVG lockups (kryth-symbol / kryth-icon / kryth-horizontal / kryth-stacked /
kryth-monochrome) are generated separately by assets/brand/generate.mjs from
kryth-emblem-transparent.png.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DESKTOP_PUBLIC = REPO / "apps" / "desktop" / "public"
DESKTOP_SRC_ASSETS = REPO / "apps" / "desktop" / "src" / "assets"

PAPER = (249, 250, 251)  # #F9FAFB, see docs/brand.md
# Representative red channel of the emblem blue. White (255) maps to alpha 0 and
# this value maps to alpha 255, which lets the red channel carry the coverage.
FG_RED = 30.0
# Coverage below this is background noise (compression artefacts, faint shadows)
# and is dropped so the un-blend below cannot amplify it.
ALPHA_CUTOFF = 10


def key_white(image: Image.Image) -> Image.Image:
    """Return `image` as RGBA with its white background made transparent.

    The artwork is opaque shapes on white, so coverage is derived from the red
    channel (white -> 0, emblem blue / black text -> 1) and the colour is
    un-blended from white so anti-aliased edge pixels keep their real colour
    instead of fringing.
    """
    rgb = image.convert("RGB")
    width, height = rgb.size
    src = rgb.load()
    out = Image.new("RGBA", (width, height))
    dst = out.load()
    scale = 255.0 / (255.0 - FG_RED)
    for y in range(height):
        for x in range(width):
            r, g, b = src[x, y]
            alpha = (255 - r) * scale
            if alpha < ALPHA_CUTOFF:
                dst[x, y] = (0, 0, 0, 0)
                continue
            if alpha > 255:
                alpha = 255.0
            cover = alpha / 255.0
            back = (1.0 - cover) * 255.0

            def un_blend(channel: int) -> int:
                value = (channel - back) / cover
                if value < 0:
                    return 0
                if value > 255:
                    return 255
                return int(round(value))

            dst[x, y] = (un_blend(r), un_blend(g), un_blend(b), int(round(alpha)))
    return out


def recolor(rgba: Image.Image, color: tuple[int, int, int]) -> Image.Image:
    """Keep the alpha channel, replace every visible pixel with `color`."""
    out = Image.new("RGBA", rgba.size, (*color, 0))
    out.putalpha(rgba.getchannel("A"))
    return out


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def data_uri(image: Image.Image) -> str:
    return "data:image/png;base64," + base64.b64encode(png_bytes(image)).decode("ascii")


def write(path: Path, payload: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    path.write_bytes(data)
    print(f"wrote {path.relative_to(REPO)} ({len(data)} bytes)")


def fit(image: Image.Image, box: tuple[int, int]) -> Image.Image:
    """Scale `image` to fit inside `box` without cropping (may be non-square)."""
    width, height = image.size
    scale = min(box[0] / width, box[1] / height)
    return image.resize((max(1, int(round(width * scale))), max(1, int(round(height * scale)))), Image.LANCZOS)


def paste_centered(canvas: Image.Image, layer: Image.Image, x: int | None = None, y: int | None = None) -> None:
    px = (canvas.width - layer.width) // 2 if x is None else x
    py = (canvas.height - layer.height) // 2 if y is None else y
    canvas.paste(layer, (px, py), layer)


def main() -> None:
    logo_source = Image.open(HERE / "kryth-logo-source.png").convert("RGB")
    lockup_source = Image.open(HERE / "kryth-lockup-source.png").convert("RGB")
    aspect = logo_source.width / logo_source.height

    emblem = key_white(logo_source)
    emblem_white = recolor(emblem, (255, 255, 255))
    write(HERE / "kryth-emblem-transparent.png", png_bytes(emblem))
    write(HERE / "kryth-emblem-white.png", png_bytes(emblem_white))

    # Smaller variants embedded as base64 by generate.mjs in the SVG lockups.
    embed_box = (320, 320)
    write(HERE / "kryth-emblem-embed.png", png_bytes(fit(emblem, embed_box)))
    write(HERE / "kryth-emblem-white-embed.png", png_bytes(fit(emblem_white, embed_box)))

    # Canonical logo file: the exact artwork on its light background.
    logo_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="95" height="80" viewBox="0 0 95 80"'
        ' role="img" aria-labelledby="title">\n'
        '  <title id="title">KRYTH emblem</title>\n'
        '  <rect width="95" height="80" fill="#F5F5F5"/>\n'
        f'  <image width="95" height="80" href="{data_uri(logo_source)}"/>\n'
        "</svg>\n"
    )
    write(HERE / "kryth-logo.svg", logo_svg)

    # App icon source for `npx tauri icon` (full-bleed paper square, emblem centred).
    icon = Image.new("RGB", (1024, 1024), PAPER)
    emblem_layer = fit(emblem, (778, 778))
    paste_centered(icon, emblem_layer)
    write(HERE / "kryth-icon-source.png", png_bytes(icon))

    # README banner: the official horizontal lockup on paper.
    banner = Image.new("RGB", (1800, 600), PAPER)
    lockup = key_white(lockup_source)
    lockup = fit(lockup, (1240, 460))
    paste_centered(banner, lockup)
    write(HERE / "kryth-banner.png", png_bytes(banner))

    # Desktop web icons.
    favicon_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 134" width="160" height="134"'
        ' role="img" aria-labelledby="title">\n'
        '  <title id="title">KRYTH emblem</title>\n'
        f'  <image width="160" height="134" href="{data_uri(fit(emblem, (160, 134)))}"/>\n'
        "</svg>\n"
    )
    write(DESKTOP_PUBLIC / "favicon.svg", favicon_svg)

    for size in (16, 32):
        layer = fit(emblem, (size, size))
        favicon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        paste_centered(favicon, layer)
        write(DESKTOP_PUBLIC / f"favicon-{size}x{size}.png", png_bytes(favicon))

    for name in ("apple-touch-icon.png", "kryth-logo.png"):
        touch = Image.new("RGB", (180, 180), PAPER)
        paste_centered(touch, fit(emblem, (140, 140)))
        write(DESKTOP_PUBLIC / name, png_bytes(touch))

    # Sidebar emblem rendered by KrythNavRail (imported as a URL by the app).
    emblem_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 269" width="320" height="269"'
        ' role="img" aria-labelledby="title">\n'
        '  <title id="title">KRYTH emblem</title>\n'
        f'  <image width="320" height="269" href="{data_uri(fit(emblem, (320, 269)))}"/>\n'
        "</svg>\n"
    )
    write(DESKTOP_SRC_ASSETS / "kryth-emblem.svg", emblem_svg)

    print(f"emblem aspect ratio: {aspect:.4f}")


if __name__ == "__main__":
    main()
