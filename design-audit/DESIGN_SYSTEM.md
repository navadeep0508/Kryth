# KRYTH Desktop — Design System

**Source of truth:** `apps/desktop/src/styles/tokens.css`, `docs/brand.md`, `docs/UI_UX_SPEC.md`, and real component files in `apps/desktop/src/`. This document defines a **new visual design direction: warm-neutral / graphite foundation**, with dark + light themes, grounded in the existing graphite/obsidian brand anchor and the `UI_UX_SPEC.md` constraints (monochrome black/white/neutral palette, restrained borders, consistent spacing/typography, clear keyboard focus, no decorative gradients/excessive cards/emoji navigation).

> This is a design specification, not an implementation. No source changes are made here.

---

## 1. Design direction

**Foundation:** warm-neutral / graphite. Surfaces are built from warm greys with subtle brown/taupe undertones rather than cool slate/blue. Accents are restrained and drawn from the graphite family. The existing brand anchor (Obsidian `#101114`, Graphite `#1D2025`) is preserved as the dark page background; KRYTH lime (`#DFFF00`) is reserved for the wordmark, active focus, and important highlights only — never ordinary text (per `docs/brand.md`).

**Two themes:** Light (Crisp Warm) and Dark (Midnight Graphite). A System Default option follows the OS.

**Palette constraints:**
- No decorative gradients.
- No emoji navigation.
- Restrained borders (1px, subtle).
- KRYTH lime used sparingly (wordmark, focus ring, critical highlights).

---

## 2. Color tokens (HEX)

### Primitive tokens

| Token | Light (Crisp Warm) | Dark (Midnight Graphite) | Use |
|---|---|---|---|
| `prim-white` | `#FFFFFF` | `#FFFFFF` | Pure white (icons on dark, text) |
| `prim-obsidian` | `#1A1816` | `#101114` | Near-black page background (dark) / near-black text (light) |
| `prim-graphite` | `#4A443E` | `#1D2025` | Graphite structure, borders, subtle text |
| `prim-surface` | `#F2EFEA` | `#24201E` | Raised panel/detail surfaces |
| `prim-warm-grey` | `#8E887F` | `#8E887F` | Muted metadata, secondary labels |
| `prim-kryth-lime` | `#DFFF00` | `#DFFF00` | Wordmark, active focus, important highlights |
| `prim-acid-gold` | `#E8FF3A` | `#E8FF3A` | Terminal wordmark (brand.md) |

### Semantic tokens

| Token | Light | Dark | Use |
|---|---|---|---|
| `bg-page` | `#F7F5F2` | `#141210` | Main page/window background |
| `bg-panel` | `#FFFFFF` | `#1C1917` | Raised panels (settings card, dialogs) |
| `bg-elevated` | `#F2EFEA` | `#24201E` | Slightly elevated surfaces (hovered rows, tab bar) |
| `bg-hover` | `#EDE9E2` | `#2C2825` | Hover state |
| `bg-selected` | `#E4DFD6` | `#3A342F` | Selected/active state |
| `bg-inset` | `#F7F5F2` | `#24201E` | Inset code blocks, pre, input fills |
| `border-default` | `#D8D3CB` | `#3A342F` | Default 1px borders |
| `border-subtle` | `#ECE8E1` | `#2C2825` | Subtle dividers, panel separators |
| `border-strong` | `#BFB5A8` | `#5A554E` | Stronger borders (input focus, active) |
| `border-focus` | `#7A6A4E` | `#C9B69A` | Focus ring (warm graphite) |
| `text-primary` | `#1A1816` | `#F5F1EB` | Main content text |
| `text-secondary` | `#5A554E` | `#C9C2B8` | Supporting content |
| `text-muted` | `#8E887F` | `#8E887F` | Metadata, captions, placeholders |
| `text-on-brand` | `#FFFFFF` | `#FFFFFF` | Text on brand accent |
| `brand-primary` | `#7A6A4E` | `#C9B69A` | Primary accent (warm graphite) |
| `brand-link` | `#5B4A3A` | `#D4C4AE` | Links, active indicators |
| `brand-active-indicator` | `#7A6A4E` | `#C9B69A` | Active tab/rail indicator accent |
| `status-success` | `#2E6B4E` | `#4CAF8A` | Success text/icon |
| `status-success-bg` | `#EAF4EF` | `#1B2E25` | Success background |
| `status-success-border` | `#BFD8CC` | `#3A5A4E` | Success border |
| `status-warning` | `#8A6414` | `#C9A22E` | Warning text/icon |
| `status-warning-bg` | `#FBF3E4` | `#2E2818` | Warning background |
| `status-warning-border` | `#E3D4A8` | `#6B5A2E` | Warning border |
| `status-error` | `#A84A4A` | `#E16B70` | Error text/icon |
| `status-error-bg` | `#FBECEC` | `#2E1B1C` | Error background |
| `status-error-border` | `#D8BFBF` | `#5A3A3C` | Error border |
| `status-info` | `#4A6A7A` | `#6E9BE8` | Info text/icon |
| `status-info-bg` | `#E8EEF4` | `#1E2A3A` | Info background |
| `status-info-border` | `#BFCCD6` | `#3A4E66` | Info border |
| `dialog-backdrop` | `rgba(26, 24, 22, 0.45)` | `rgba(16, 14, 12, 0.6)` | Modal backdrop |
| `dialog-border` | `#D8D3CB` | `#3A342F` | Dialog border |

> The existing `tokens.css` light bg `#F5F7FC` / dark bg `#101827` are the closest current anchors. The warm-neutral direction shifts light toward `#F7F5F2` (warm off-white) and keeps dark anchored on obsidian `#101114`/`#141210` (warm graphite). Brand shifts from cool cobalt `#315FAD`/`#527DCE` to warm graphite `#7A6A4E`/`#C9B69A`.

---

## 3. Typography

**Font stack (from `tokens.css`):**
- Display/UI: `Inter`, `Geist` (system fallback: `-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif`)
- Mono: `JetBrains Mono`, `Geist Mono`, `Cascadia Code`, `Consolas, monospace`

**Type scale (4px spacing grid base):**

| Scale | Size | Line height | Weight | Use |
|---|---|---|---|---|
| `text-10` | 10px | 14px | 600 | Captions, section labels, badges, uppercase tracking-wider |
| `text-11` | 11px | 16px | 400/500 | Secondary labels, metadata, small body |
| `text-xs` | 12px | 18px | 400 | Body small |
| `text-sm` | 13px | 20px | 400 | Body default |
| `text-base` | 14px | 22px | 400 | Body large |
| `text-lg` | 16px | 24px | 500 | Headings small |
| `text-xl` | 18px | 24px | 600 | Headings medium |
| `text-2xl` | 20px | 28px | 600 | Headings large (H1 on Welcome/Splash) |
| `text-display` | 24px | 32px | 700 | Display wordmarks (logo lockups) |

**Letter tracking:**
- Section labels / uppercase captions: `tracking-wider` (0.05em)
- Mono text: default, tabular-nums for numbers
- Headings: `tracking-tight`

**Monospace contexts:** code blocks, diff preview, params JSON, file paths, terminal, commit status chars (`index_status`/`worktree_status`).

---

## 4. Spacing grid (4px base)

| Token | Value | Use |
|---|---|---|
| `space-0` | 0 | — |
| `space-0.5` | 2px | Tight internal gaps |
| `space-1` | 4px | Compact padding/gap |
| `space-1.5` | 6px | Small gaps |
| `space-2` | 8px | Default padding |
| `space-2.5` | 10px | Section padding |
| `space-3` | 12px | Card padding |
| `space-3.5` | 14px | Section padding |
| `space-4` | 16px | Default section padding |
| `space-5` | 20px | Larger sections |
| `space-6` | 24px | Page-level padding |
| `space-8` | 32px | Major whitespace |

Layout constants (from `docs/UI_UX_SPEC.md`):
- Activity rail ≈ 56px
- Explorer ≈ 250px
- Agent panel ≈ 380px
- Bottom panel ≈ 220px
- Editor flexes (remaining space)

Panel header height: `h-9` (36px); editor tab bar height: `h-9` (36px); breadcrumb height: `h-7` (28px).

---

## 5. Radius, borders, shadows

| Token | Value | Use |
|---|---|---|
| `radius-xs` | 4px | Chips, badges, small pills |
| `radius-sm` | 6px | Buttons, inputs, cards |
| `radius-md` | 8px | Panels, modals |
| `radius-lg` | 12px | Dialogs, large cards |
| `radius-xl` | 16px | Logo circles, Welcome hero |
| `border-width` | 1px | All borders |
| `shadow-xs` | 0 1px 2px rgba(0,0,0,0.04) | Subtle elevation |
| `shadow-sm` | 0 4px 6px rgba(0,0,0,0.06) | Cards |
| `shadow-lg` | 0 20px 25px -5px rgba(0,0,0,0.15), 0 10px 10px -5px rgba(0,0,0,0.04) | Dialogs, overlays |

Border style: solid 1px, no dashed/dotted decorative borders. No gradients.

---

## 6. Z-index scale

| Layer | Value | Use |
|---|---|---|
| `z-base` | 0 | Page content |
| `z-dropdown` | 10 | Dropdowns, popovers |
| `z-sticky` | 20 | Tab bars, headers |
| `z-modal-backdrop` | 50 | Modal backdrops (observed `z-50`) |
| `z-modal` | 55 | Modal content |
| `z-palette` | 60 | Command palette (observed `z-[60]`) |
| `z-toast` | 70 | Toasts / saved notices |

---

## 7. Motion

| Token | Value | Use |
|---|---|---|
| `ease-out` | `cubic-bezier(0.4, 0, 0.2, 1)` | Standard enters/exits |
| `duration-fast` | 150ms | Hover, focus, toggle |
| `duration-base` | 250ms | Panel opens, dialogs |
| `duration-slow` | 400ms | Page transitions |

- `kryth-dialog-enter` enter class observed on modals.
- Intelligence progress bar uses `[transition-timing-function:var(--ease-out)]` `duration-200`.
- Reduced motion: honor `prefers-reduced-motion: reduce` — disable non-essential animation; keep status spinners as state indicators.

---

## 8. Component specifications

### Button
- Sizes: `xs` (h-6, text-[10px]), `sm` (h-7, text-[11px]/text-xs), `md` (h-8/9), `lg` (h-10)
- Variants: primary (brand-primary bg, text-on-brand), secondary (bg-elevated, text-primary), ghost (transparent, text-primary), subtle (border, text-muted), danger (status-error)
- States: default, hover (bg-selected), active/pressed, disabled (text-muted, opacity 40%), focus-visible ring (border-focus, 2px)
- Font: font-medium, uppercase tracking for small labels, mono for shortcuts

### IconButton
- Square touch target, `shrink-0`, `active` state toggles brand-active-indicator accent; `focus-visible:ring-2 focus-visible:ring-[var(--brand-focus-ring)]`

### Card
- Variants: default (border border-default, bg-panel), elevated (shadow-lg, border-dialog-border), muted (border border-subtle, bg-elevated)
- Radius: radius-md default, radius-lg for dialogs

### Input / Select / Textarea
- Fill: bg-surface (input), border border-default, text text-primary, placeholder text-muted
- Focus: border-focus, ring-2 ring-[var(--brand-focus-ring)]/25
- Size: text-xs, font-mono for code-like fields (paths, keys, commands), font-sans for prose

### Badge
- Variants: primary/secondary/default/info/warning/danger/success with corresponding status colors; text-[10px], font-mono, radius-xs

### Kbd
- Inline key caps: radius-xs, border border-default, bg-inset, text-[11px], font-mono, px-1.5 py-0.5

### PanelHeader
- Height h-9 (36px), border-b border-subtle, bg-elevated, title text-[10px] font-semibold uppercase tracking-wider text-muted; actions row to the right

### EmptyState
- Centered icon + title (text-[var(--text-primary)]) + description (text-[var(--text-muted)]) + optional action; py-10-12 px-4

### ErrorBanner
- border border-status-error-border, bg status-error-bg, text status-error-font-mono text-xs; dismiss action

### Diff (EditorPanel)
- Inserted: status-success-bg (#EAF4EF light / #1B2E25 dark) with + count; Removed: status-error-bg (#FBECEC light / #2E1B1C dark) with − count; status badges A/D/M (added/deleted/modified)

### Terminal
- Dark theme `MIDNIGHT_DARK_XTERM`: bg `#101827`, fg `#F1F5FC`, cursor `#86ACF0`, ANSI 16-color
- Light theme `CRISP_LIGHT_XTERM`: bg `#FFFFFF`, fg `#17243A`, cursor `#315FAD`, ANSI 16-color
- Font: `JetBrains Mono, Geist Mono, Cascadia Code, Consolas, monospace`, lineHeight 1.35

---

## 9. Theme application

- Light theme = Crisp Warm (bg-page `#F7F5F2`, text `#1A1816`, brand `#7A6A4E`)
- Dark theme = Midnight Graphite (bg-page `#141210`, text `#F5F1EB`, brand `#C9B69A`)
- System Default = follows OS light/dark
- Monaco themes: `kryth-light` (editor bg `#FFFFFF`) and `kryth-midnight` (editor bg `#101827`) re-tokenized to match the warm-neutral surface values above; editor foreground/text aligned to `text-primary`/`text-secondary`
- xterm themes switched by `resolveTheme(theme)` in `TerminalPanel.tsx`; apply `MIDNIGHT_DARK_XTERM` / `CRISP_LIGHT_XTERM` color maps updated to warm-neutral values

---

## 10. Accessibility notes (from UI_UX_SPEC.md review gate)

- Contrast: text-primary on bg-panel meets WCAG AA for body text; text-muted must not be used for sole means of conveying information.
- Keyboard focus: focus-visible ring (border-focus, 2px) on all interactive elements; focus trapping in modals/palette; Escape closes overlays.
- All icons have `aria-label`; buttons have `type="button"`.
- Scroll ownership: panels use `overflow-y-auto`; modals use `max-h-[68vh] overflow-y-auto`.
- Hover/active/disabled states defined for every variant above.
- No reliance on color alone: badges include text labels; status uses color + icon + text.

---

## 11. Files to update when implementing

- `apps/desktop/src/styles/tokens.css` — re-tokenize light/dark to warm-neutral/graphite values
- `apps/desktop/src/components/SettingsModal.tsx` — theme cards: replace Crisp Light / Midnight Blue swatches with warm-neutral light/dark
- `apps/desktop/src/panels/EditorPanel.tsx` — re-tokenize `kryth-light` / `kryth-midnight` Monaco themes
- `apps/desktop/src/panels/TerminalPanel.tsx` — update `MIDNIGHT_DARK_XTERM` / `CRISP_LIGHT_XTERM` ANSI maps
- `apps/desktop/src/components/UI.tsx` — align component variants to new token names
