#!/usr/bin/env node
/**
 * Generates the KRYTH brand SVG lockups from the official logo artwork.
 *
 * Usage: node assets/brand/generate.mjs
 *
 * Inputs (both produced by assets/brand/generate_png.py from
 * kryth-logo-source.png, the exact official emblem artwork):
 *   kryth-emblem-embed.png       transparent emblem, embedded as base64
 *   kryth-emblem-white-embed.png white emblem for the monochrome mask
 *
 * Outputs (all in this directory):
 *   kryth-symbol.svg      emblem only, on transparent
 *   kryth-icon.svg        app icon: light squircle + emblem
 *   kryth-horizontal.svg  emblem + wordmark
 *   kryth-stacked.svg     emblem + wordmark + tagline
 *   kryth-monochrome.svg  single-color (currentColor) horizontal lockup
 */
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const OUT_DIR = dirname(fileURLToPath(import.meta.url));

/* ------------------------------------------------------------------ */
/* Palette (see docs/brand.md)                                         */
/* ------------------------------------------------------------------ */
const SLATE = "#7583B2";
const INK = "#000000";
const PAPER = "#F9FAFB";

/* ------------------------------------------------------------------ */
/* Emblem artwork                                                      */
/* ------------------------------------------------------------------ */
const EMBED_WIDTH = 320;
const EMBED_HEIGHT = 269; // 512x430 source scaled to 320 wide
const EMBLEM_ASPECT = 512 / 430;

const dataUri = (name) =>
  `data:image/png;base64,${readFileSync(join(OUT_DIR, name)).toString("base64")}`;

const EMBLEM_URI = dataUri("kryth-emblem-embed.png");
const EMBLEM_WHITE_URI = dataUri("kryth-emblem-white-embed.png");

/**
 * Emblem image filling `width` at the artwork's aspect ratio, centred on
 * `centerX`/`centerY` (or placed at `x`/`y` when only those are given).
 */
function emblemImage({ x, y, width, centerX, centerY, uri = EMBLEM_URI, id = "" }) {
  const height = width / EMBLEM_ASPECT;
  const px = centerX !== undefined ? centerX - width / 2 : x;
  const py = centerY !== undefined ? centerY - height / 2 : y;
  return (
    `<image${id ? ` id="${id}"` : ""} x="${round(px)}" y="${round(py)}"` +
    ` width="${round(width)}" height="${round(height)}" href="${uri}"/>`
  );
}

function round(n) {
  return Number(n.toFixed(2));
}

/* ------------------------------------------------------------------ */
/* Lockup builders                                                      */
/* ------------------------------------------------------------------ */
const SERIF = "Georgia, 'Iowan Old Style', 'Times New Roman', serif";
const SANS = "Inter, 'Segoe UI', Arial, sans-serif";

const svg = (viewBox, body, title) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" role="img" aria-labelledby="title">\n` +
  `  <title id="title">${title}</title>\n${body}\n</svg>\n`;

function write(name, contents) {
  writeFileSync(join(OUT_DIR, name), contents, "utf8");
  console.log(`wrote ${name} (${contents.length} bytes)`);
}

const WORDMARK_ATTRS =
  `font-family="${SERIF}" font-weight="700" font-size="52" letter-spacing="-1"`;

const TAGLINE = "ARTIFICIAL INTELLIGENCE";

/* --- outputs ------------------------------------------------------- */

// 1. Emblem only
write(
  "kryth-symbol.svg",
  svg("0 0 100 100", `  ${emblemImage({ x: 0, y: 0, width: 100, centerY: 50 })}`, "KRYTH emblem"),
);

// 2. App icon (light squircle, matches the brand board's "Iconic Emblem")
write(
  "kryth-icon.svg",
  svg(
    "0 0 128 128",
    `  <rect width="128" height="128" rx="28" fill="${PAPER}"/>\n  ` +
      emblemImage({ x: 18, y: 0, width: 92, centerY: 64 }),
    "KRYTH app icon",
  ),
);

// 3. Horizontal lockup: emblem + wordmark
write(
  "kryth-horizontal.svg",
  svg(
    "0 0 272 112",
    `  ${emblemImage({ x: 8, y: 0, width: 88, centerY: 56 })}` +
      `\n  <text x="118" y="67" fill="${INK}" ${WORDMARK_ATTRS}>kryth</text>`,
    "KRYTH — Artificial Intelligence brand mark and wordmark",
  ),
);

// 4. Stacked lockup: emblem + wordmark + tagline (primary brand board layout)
write(
  "kryth-stacked.svg",
  svg(
    "0 0 400 315",
    `  ${emblemImage({ x: 115, y: 0, width: 170, centerY: 93 })}` +
      `\n  <text x="202.4" y="248" fill="${INK}" text-anchor="middle" font-family="${SERIF}" font-weight="700" font-size="78" letter-spacing="-1.2">kryth</text>` +
      `\n  <text x="202.4" y="296" fill="${SLATE}" text-anchor="middle" font-family="${SANS}" font-weight="500" font-size="14.5" letter-spacing="4.8">${TAGLINE}</text>`,
    "KRYTH — Artificial Intelligence",
  ),
);

// 5. Monochrome lockup: single color, inherits `color` from context.
//    The white emblem is used as a luminance mask so the mark keeps the
//    official artwork instead of a re-drawn approximation.
const monoBox = { x: 8, y: 0, width: 88, centerY: 56 };
const monoHeight = monoBox.width / EMBLEM_ASPECT;
const monoY = round(monoBox.centerY - monoHeight / 2);
write(
  "kryth-monochrome.svg",
  svg(
    "0 0 272 112",
    `  <defs>\n` +
      `    <mask id="kryth-emblem-mask" maskUnits="userSpaceOnUse" x="8" y="${monoY}" width="88" height="${round(monoHeight)}">\n` +
      `      ${emblemImage({ ...monoBox, y: monoY, centerY: undefined, uri: EMBLEM_WHITE_URI })}\n` +
      `    </mask>\n` +
      `  </defs>\n` +
      `  <rect x="8" y="${monoY}" width="88" height="${round(monoHeight)}" fill="currentColor" mask="url(#kryth-emblem-mask)"/>` +
      `\n  <text x="118" y="67" fill="currentColor" ${WORDMARK_ATTRS}>kryth</text>`,
    "KRYTH monochrome logo",
  ),
);
