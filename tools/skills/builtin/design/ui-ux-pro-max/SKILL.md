---
name: ui-ux-pro-max
description: Design intelligence for professional UI/UX across platforms: design systems, UX patterns, accessibility, responsive design, and component selection.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/nextlevelbuilder/ui-ux-pro-max-skill
  author: NextLevelBuilder
  version: 2.15.0
  repository: https://github.com/nextlevelbuilder/ui-ux-pro-max-skill
  license-file: LICENSE
  activation-triggers: design system, ux, accessibility, responsive, component selection, ui patterns, pattern, design intelligence, component architecture
  design-role: ux-and-accessibility
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# UI/UX Pro Max (KRYTH built-in)

Adapted from the official NextLevelBuilder skill at https://github.com/nextlevelbuilder/ui-ux-pro-max-skill (MIT License). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**UX and accessibility.** This skill owns design systems, UX patterns, accessibility, responsive design, and component selection. It works with `impeccable` (consistency/polish) and `web-design-guidelines` (implementation review). It selects components from the existing conventions and never introduces a competing component library or design system.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System in `apps/desktop/src/styles/tokens.css` (light default, dark mode, neutral black/white/gray palette, Inter/SF Pro typography, 4px spacing grid, radius 4px–16px, restrained motion, semantic status colors). All component selection and UX decisions must map to these tokens and existing component conventions.

## Design systems, UX patterns, and component selection

- **Use existing components first.** Before writing custom UI, check what KRYTH already provides (Sidebar, Card, Dialog, Sheet, Tabs, Input, Button, Badge, Separator, Skeleton, Spinner, Toast, Empty, Accordion, ToggleGroup). Compose, don't reinvent.
- **Settings page = Tabs + Card + form controls.** Dashboard = Sidebar + Card + Chart + Table.
- **Use built-in variants before custom styles:** `variant="outline"`, `size="sm"`, etc.
- **Use semantic colors:** `bg-primary`, `text-muted-foreground` — never raw values like `bg-blue-500`. Map to tokens.css variables (`--btn-primary-bg`, `--text-primary`, etc.).
- **Use `cn()` for conditional classes** (or the project's class-variance-authority equivalent); don't write manual template literal ternaries.
- **No manual `z-index` on overlay components.** Dialog, Sheet, Popover handle their own stacking (tokens.css z-index layers: base/sticky/sidebar/toolbar/popover/dialog/palette/toast/splash).

## Accessibility (WCAG 2.2 AA)

- Icon-only buttons need `aria-label`; form controls need `<label>` or `aria-label`; interactive elements need keyboard handlers (`onKeyDown`/`onKeyUp`).
- `<button>` for actions, `<a>`/`<Link>` for navigation (not `<div onClick>`); images need `alt` (or `alt=""` if decorative); decorative icons need `aria-hidden="true"`.
- Async updates (toasts, validation) need `aria-live="polite"`; semantic HTML before ARIA.
- Headings hierarchical `<h1>`–`<h6>`; include a skip link to main content; `scroll-margin-top` on heading anchors.
- Visible focus: `focus-visible` ring; never `outline-none` without a replacement; group focus with `:focus-within` for compound controls; sticky headers/overlays must not cover the focused element.

## Forms

- Inputs need `autocomplete` and meaningful `name`; correct `type` (`email`, `tel`, `url`, `number`) and `inputmode`; never block paste.
- Labels clickable (`htmlFor` or wrapping control); disable spellcheck on emails/codes/usernames.
- Checkboxes/radios: label + control share a single hit target; submit button stays enabled until the request starts, spinner during request.
- Errors inline next to fields; focus the first error on submit; placeholders end with `…` and show an example pattern.
- `autocomplete="off"` on non-auth fields; warn before navigation with unsaved changes.

## Responsive design

- Flex/grid over JS measurement for layout; flex children need `min-w-0` to allow text truncation.
- Full-bleed layouts need `env(safe-area-inset-*)` for notches; avoid unwanted scrollbars (`overflow-x-hidden` on containers).
- `touch-action: manipulation`; `-webkit-tap-highlight-color` set intentionally; `overscroll-behavior: contain` in modals/drawers/sheets.
- Drag/swipe/pinch gestures need tap/click and keyboard alternatives unless essential; `autoFocus` sparingly (desktop only, single primary input).

## Content handling

- Text containers handle long content: `truncate`, `line-clamp-*`, or `break-words`; handle empty states (don't render broken UI for empty strings/arrays).
- User-generated content: anticipate short, average, and very long inputs.
- Images need explicit `width` and `height` (prevents CLS); below-fold images `loading="lazy"`; above-fold critical images `priority`/`fetchpriority="high"`.

## Navigation and state

- URL reflects state — filters, tabs, pagination, expanded panels in query params; links use `<a>`/`<Link>` (Cmd/Ctrl+click, middle-click support).
- Destructive actions need a confirmation modal or undo window — never immediate.

## Dark mode and theming

- `color-scheme: dark` on `<html>` for dark themes (fixes scrollbar, inputs); `<meta name="theme-color">` matches page background.
- Native `<select>`: explicit `background-color` and `color` (Windows dark mode).
- KRYTH toggles dark via `class="dark"` on `<html>`; tokens.css provides dark values for every token.

## Performance

- Large lists (>50 items): virtualize (`content-visibility: auto`); no layout reads in render (`getBoundingClientRect`, `offsetHeight`, `offsetWidth`, `scrollTop`); batch DOM reads/writes.
- Prefer uncontrolled inputs; controlled inputs must be cheap per keystroke.
- Prefer `<video autoplay muted loop playsinline>` over animated GIF; provide a still alternative.

## Copy and i18n

- Active voice: "Install the CLI" not "The CLI will be installed"; title case for headings/buttons; numerals for counts ("8 deployments"); specific button labels ("Save API Key" not "Continue").
- Error messages include a fix/next step, not just the problem; second person; avoid first person.
- Dates/numbers via `Intl.DateTimeFormat` / `Intl.NumberFormat`; detect language via `Accept-Language` / `navigator.languages`; wrap brand names/code tokens with `translate="no"`.

## Anti-patterns (flag these)

- `user-scalable=no` or `maximum-scale=1`; `onPaste` with `preventDefault`; `transition: all`; `outline-none` without replacement; inline `onClick` navigation without `<a>`; `<div>`/`<span>` with click handlers; images without dimensions; large arrays `.map()` without virtualization; form inputs without labels; icon buttons without `aria-label`; hardcoded date/number formats; `autoFocus` without justification; animated GIF when compressed video suits; gesture-only action without tap/click/keyboard alternative.

## Attribution

Source: NextLevelBuilder, "UI/UX Pro Max" agent skill, https://github.com/nextlevelbuilder/ui-ux-pro-max-skill. MIT License — see LICENSE in this folder.
