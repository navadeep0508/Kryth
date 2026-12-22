# KRYTH brand and terminal design

KRYTH's terminal opening uses a six-row block wordmark in Acid Gold (`#E8FF3A`). The returning-session lockup uses a compact geometric K beside the wordmark. Unicode art has an ASCII fallback, and color can be disabled for monochrome terminals. The SVG files in [`assets/brand/`](../assets/brand/) are the source artwork for web, documentation, and app use.

## Logo files

The official logo is the blue burst emblem in [`kryth-logo.svg`](../assets/brand/kryth-logo.svg) (raster artwork embedded in SVG). All other logo assets are derived from it.

| File | Use |
| --- | --- |
| `kryth-logo.svg` | Canonical logo file — the exact official emblem artwork |
| `kryth-logo-source.png` | Official emblem artwork raster (generator input) |
| `kryth-lockup-source.png` | Official horizontal lockup artwork, emblem + wordmark (generator input) |
| `kryth-banner.png` | README banner lockup |
| `kryth-symbol.svg` | Emblem on a transparent background |
| `kryth-horizontal.svg` | Emblem and wordmark lockup |
| `kryth-stacked.svg` | Emblem, wordmark, and tagline lockup |
| `kryth-monochrome.svg` | Single-color wordmark lockup (inherits `currentColor`) |
| `kryth-icon.svg` | App icon: light squircle with the emblem |

### Regenerating logo assets

```powershell
python assets/brand/generate_png.py                     # raster + embedded-SVG assets (needs Pillow)
node assets/brand/generate.mjs                          # SVG lockups
cd apps/desktop; npx tauri icon ..\..\assets\brand\kryth-icon-source.png   # Tauri app icon set
```

The desktop app's favicons and PWA icons live in `apps/desktop/public/`; the sidebar emblem used by `KrythNavRail` is `apps/desktop/src/assets/kryth-emblem.svg`.

## Design tokens

| Token | Color | Use |
| --- | --- | --- |
| Obsidian | `#101114` | Optional branded surfaces; terminal backgrounds remain user-controlled |
| Graphite | `#1D2025` | Subtle structure |
| Surface | `#252930` | Raised code and detail areas |
| Muted | `#858B91` | Metadata and secondary labels |
| Primary | `#ECEDEF` | Main content |
| Secondary | `#A1A5AD` | Supporting content |
| KRYTH lime | `#DFFF00` | Wordmark, active focus, and important highlights |

The live terminal theme is centralized in `ui/theme/palette.py`. Status colors are muted and reserved for success, warning, and error states. The acid accent is not used for ordinary text.

## Welcome and keyboard interaction

The opening view shows live model, workspace, session, version, and branch details when available, plus a previous task title for resumed sessions. It links to implemented commands: `/help`, `/model`, `/sessions`, and `/config`. Narrow or short terminals hide optional copy and metadata. `ui.animations = false` disables the startup reveal and animated indicators; `KRYTH_REDUCED_MOTION=1` and `KRYTH_NO_ANIMATION=1` provide environment overrides.

The composer keeps Enter to send, Ctrl+J for a newline, and `/` for command suggestions. Ctrl+P opens the same handler-backed command picker. The status bar shortens optional metadata as terminal width decreases.
