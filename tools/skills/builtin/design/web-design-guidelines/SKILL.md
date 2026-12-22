---
name: web-design-guidelines
description: Web interface implementation standards for accessibility, usability, and frontend quality — implementation review checklist.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/vercel-labs/web-interface-guidelines
  author: Vercel Labs
  version: 1.0.0
  repository: https://github.com/vercel-labs/web-interface-guidelines
  license-file: LICENSE
  activation-triggers: review, audit, accessibility, implementation, standards, compliance, checklist, frontend quality, usability
  design-role: implementation-review
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Web Interface Guidelines (KRYTH built-in)

Adapted from the official Vercel Labs skill at https://github.com/vercel-labs/web-interface-guidelines (MIT License). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Implementation review.** After a design is implemented, this skill reviews the rendered code for compliance: accessibility, focus states, forms, animation, typography, content handling, images, performance, navigation, touch, safe areas, dark mode, i18n, hydration safety, hover states, and copy. It produces terse, clickable `file:line` findings grouped by file. It does not rewrite code itself — it reports what to fix.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System in `apps/desktop/src/styles/tokens.css` (light default, dark mode via `class="dark"`, neutral palette, Inter/SF Pro typography, 4px spacing grid, radius, restrained motion, semantic status colors). All guideline checks must map to these tokens.

## Review rules

### Accessibility
- Icon-only buttons need `aria-label`; form controls need `<label>` or `aria-label`.
- Interactive elements need keyboard handlers (`onKeyDown`/`onKeyUp`); `<button>` for actions, `<a>`/`<Link>` for navigation (not `<div onClick>`).
- Images need `alt` (or `alt=""` if decorative); decorative icons need `aria-hidden="true"`; async updates need `aria-live="polite"`.
- Semantic HTML (`<button>`, `<a>`, `<label>`, `<table>`) before ARIA; headings hierarchical `<h1>`–`<h6>`; skip link to main content; `scroll-margin-top` on heading anchors; meaningful media needs captions/transcripts; media controls need keyboard support.

### Focus states
- Interactive elements need visible focus (`focus-visible` ring or equivalent); never `outline-none` / `outline: none` without a focus replacement; use `:focus-visible` over `:focus`; group focus with `:focus-within` for compound controls; sticky headers/footers/overlays must not cover the focused element.

### Forms
- Inputs need `autocomplete` and meaningful `name`; correct `type` and `inputmode`; never block paste; labels clickable (`htmlFor` or wrapping); disable spellcheck on emails/codes/usernames.
- Checkboxes/radios: label + control share a single hit target; submit button stays enabled until the request starts, spinner during request; errors inline next to fields; focus first error on submit; placeholders end with `…`; `autocomplete="off"` on non-auth fields; warn before navigation with unsaved changes.

### Animation
- Honor `prefers-reduced-motion` (reduced variant or disable); animate `transform`/`opacity` only (compositor-friendly); never `transition: all` — list properties explicitly; correct `transform-origin`; SVG transforms on `<g>` wrapper with `transform-box: fill-box; transform-origin: center`; animations interruptible; autoplay motion >5s needs pause/stop/hide controls; muted decorative loops stop under `prefers-reduced-motion`.

### Typography
- `…` not `...`; curly quotes `“` `”` not straight `"`; non-breaking spaces (`10&nbsp;MB`, `⌘&nbsp;K`, brand names); loading states end with `…`; `font-variant-numeric: tabular-nums` for number columns; `text-wrap: balance` or `text-pretty` on headings.

### Content handling
- Text containers handle long content (`truncate`, `line-clamp-*`, `break-words`); flex children need `min-w-0`; handle empty states; anticipate short, average, and very long user-generated inputs.

### Images
- `` needs explicit `width` and `height` (prevents CLS); below-fold images `loading="lazy"`; above-fold critical images `priority` or `fetchpriority="high"`.

### Performance
- Large lists (>50 items): virtualize; no layout reads in render; batch DOM reads/writes; prefer uncontrolled inputs; `<link rel="preconnect">` for CDN/asset domains; critical fonts `<link rel="preload" as="font">` with `font-display: swap`; prefer `<video autoplay muted loop playsinline>` over animated GIF with still alternative.

### Navigation and state
- URL reflects state (filters, tabs, pagination, expanded panels in query params); links use `<a>`/`<Link>`; deep-link all stateful UI; destructive actions need confirmation modal or undo window.

### Touch and interaction
- `touch-action: manipulation`; `-webkit-tap-highlight-color` set intentionally; `overscroll-behavior: contain` in modals/drawers/sheets; `overscroll-behavior: none` on `<html>` inside `@media (pointer: fine)`; during drag disable text selection and `inert` on dragged elements; gestures need tap/click and keyboard alternatives; `autoFocus` sparingly.

### Safe areas and layout
- Full-bleed layouts need `env(safe-area-inset-*)`; avoid unwanted scrollbars (`overflow-x-hidden` on containers); flex/grid over JS measurement.

### Dark mode and theming
- `color-scheme: dark` on `<html>` for dark themes; `<meta name="theme-color">` matches page background; native `<select>`: explicit `background-color` and `color`.

### Locale and i18n
- Dates/times via `Intl.DateTimeFormat`; numbers/currency via `Intl.NumberFormat`; detect language via `Accept-Language`/`navigator.languages` (not IP); wrap brand names/code tokens with `translate="no"`.

### Hydration safety
- Inputs with `value` need `onChange` (or `defaultValue` for uncontrolled); guard date/time rendering against hydration mismatch; `suppressHydrationWarning` only where truly needed.

### Hover and interactive states
- Buttons/links need `hover:` state; interactive states increase contrast (hover/active/focus more prominent than rest).

### Content and copy
- Active voice; title case for headings/buttons; numerals for counts; specific button labels ("Save API Key" not "Continue"); error messages include fix/next step; second person; `&` over "and" where space-constrained.

### Anti-patterns (flag these)
- `user-scalable=no` or `maximum-scale=1`; `onPaste` with `preventDefault`; `transition: all`; `outline-none` without replacement; inline `onClick` navigation without `<a>`; `<div>`/`<span>` with click handlers; images without dimensions; large `.map()` without virtualization; form inputs without labels; icon buttons without `aria-label`; hardcoded date/number formats; `autoFocus` without justification; animated GIF when compressed video suits; gesture-only action without tap/click/keyboard alternative.

## Output format

Group by file. Use `file:line` format (VS Code clickable). Terse findings, no preamble:

```
## src/Button.tsx
src/Button.tsx:42 - icon button missing aria-label
src/Button.tsx:18 - input lacks label
src/Button.tsx:55 - animation missing prefers-reduced-motion
src/Button.tsx:67 - transition: all → list properties

## src/Modal.tsx
src/Modal.tsx:12 - missing overscroll-behavior: contain
src/Modal.tsx:34 - "..." → "…"

## src/Card.tsx
✓ pass
```

State issue + location. Skip explanation unless the fix is non-obvious.

## Attribution

Source: Vercel Labs, "Web Interface Guidelines" agent skill, https://github.com/vercel-labs/web-interface-guidelines. MIT License — see LICENSE in this folder.
