# KRYTH Desktop — Design Specification

This file defines the layout, tokens, typography, spacing, panel rules, and Tauri/WebView2 safe-area constants. `PRODUCT.md` defines product truth. `design-system/MASTER.md` defines the design-system reference.

## 1. Color and tokens
Source of truth: `apps/desktop/src/styles/tokens.css`.

| Role | Token | Value |
|---|---|---|
| Canvas | `--bg-main` | `#FFFFFF` |
| Subtle surface | `--bg-subtle` | `#F5F5F7` |
| Sidebar | `--bg-sidebar` | `#F7F7F8` |
| Panel | `--bg-panel` | `#FFFFFF` |
| Hover | `--bg-hover` | `#ECECEE` |
| Selected | `--bg-selected` | `#E8F2FF` |
| Hairline | `--border-default` | `#E5E5EA` |
| Strong hairline | `--border-strong` | `#D1D1D6` |
| Primary text | `--text-primary` | `#1D1D1F` |
| Secondary text | `--text-secondary` | `#636366` |
| Muted text | `--text-muted` | `#6B6B70` |
| Accent | `--kryth-brand` | `#165DFF` |
| Accent hover | `--kryth-brand-hover` | `#1352E0` |
| Success | `--status-success` | `#34C759` (text `#176B32`) |
| Warning | `--status-warning` | `#FF9500` (text `#8F5500`) |
| Error | `--status-error` | `#FF3B30` (text `#C7000B`) |
| Primary button | `--btn-primary-bg` / `--btn-primary-fg` | `#1D1D1F` / `#FFFFFF` |
| Diff add / remove background | `--diff-add-bg` / `--diff-remove-bg` | `#E8F3FF` / `#FDECEA` |
| Diff add / remove text | `--diff-add-fg` / `--diff-remove-fg` | `#0B6B2C` / `#B3261E` |

Accent rule: `#165DFF` appears only on active navigation, focus rings, running state, selection, and light bloom. Everything else is neutral or semantic status.

## 2. Typography scale
| Token | Size | Use |
|---|---|---|
| `--text-2xs` | 10px | Badges, metadata only |
| `--text-xs` | 11px | Captions, section labels |
| `--text-sm` | 12px | Controls, tables, compact rows |
| `--text-base` | 13px | Body UI, composer input, messages |
| `--text-md` | 14px | Emphasized body, section headers |
| `--text-lg` | 16px | Panel titles |
| `--text-xl` | 20px | View titles |
| Home hero | 36px / 1.1 / -0.035em | One headline only |

Fonts:
- UI: `--font-sans` (Geist Variable, Inter, Segoe UI).
- Display: `--font-display` (same family, tighter tracking).
- Code, paths, telemetry, keycaps: `--font-mono` (JetBrains Mono, Cascadia Code).
- Weights: 400, 500, 600. No 700+ headings.
- Use `tabular-nums` for counts, timers, line numbers.
- Use sentence case. Do not use wide-tracked all-caps labels except tiny metadata.

## 3. Spacing and layout
- 4px grid: 4, 8, 12, 16, 20, 24, 32.
- Sidebar: 240px expanded, 56px collapsed.
- Main content max width: 768px for chat; 1024px for settings and management views.
- Right panel: default 42% width, clamp 320–680px.
- Titlebar: 32px fixed.
- Browser tab strip: 36px. Browser toolbar: 44px minimum.
- Execution header: 48px.
- Composer: max 640px hero, 768px session.
- Radius: 8px controls, 10px small panels, 12px panels, 16px composer only.
- Window targets: 1280px, 1440px, narrow split 900px. At 900px, settings provider rail stacks above detail (`lg` breakpoint 1024px).

## 4. Panel and borderless checklist rules
- One surface level per region. Use spacing or a single hairline instead of nested bordered cards.
- Panel: background `--bg-panel`, border `1px solid --border-default`, radius 12px. No shadow unless floating (popover, composer, modal).
- List rows: no card border; use `divide-y` hairlines or spacing. Hover uses `--bg-hover`. Selected uses `--bg-selected`.
- Checks/timelines: borderless rows. Status icon or dot, then label, then optional meta. No boxes around each step.
- Tool calls: one quiet surface per call, compact header, detail expands in place. Do not nest a card inside a card.
- Empty, loading, error states:
  - Empty: icon tile or bare icon, short title, one line of guidance, optional action.
  - Loading: spinner or progress bar with a label. Do not show stale empty state while loading.
  - Error: inline banner near the affected area with `role="alert"`.
- Every list or panel needs explicit empty, loading, error, and populated states.

## 5. Interaction and motion
- Press feedback: `.t-press` from `styles/transitions.css`.
- Focus: global `:focus-visible` outline, `2px solid var(--kryth-border-focus)`, offset 1px. Never remove focus without replacement.
- Hover-only controls must also show on `:focus-within`.
- Motion uses transitions.dev tokens. Respect `prefers-reduced-motion: reduce`.
- No decorative gradient text, no tiled hero grid, no idle pulse on static states.
- Primary accent bloom: light box-shadow ring on active composer, browser agent control, or loader. Keep opacity low.

## 6. Tauri titlebar and WebView2 safe-area constants
Source: `apps/desktop/src-tauri/tauri.conf.json` (`decorations: false`, default 1280×800, min 800×600).

| Constant | Value | Rule |
|---|---|---|
| Titlebar height | 32px (`h-8`) | `data-testid="kryth-titlebar"`, `data-tauri-drag-region` |
| Window button width | 44px (`w-11`) | Min / Max / Close sit at right edge |
| Drag region | Left flexible area | Never put interactive controls inside the drag region |
| Top content safe offset | 32px | All shells start below the titlebar. No view may draw under it |
| Onboarding/splash drag strip | 32px | No window buttons; drag area only |
| WebView2 browser surface | Inside `managed-browser-surface-host` | Surface rect comes from `browserSetSurface`; do not overlay controls on top of live surface |
| Browser glow | inset 2px + outer soft ring, `#165DFF` at 30–35% | Visible only when the agent controls a started browser page |
| Top edge clearance | 8px min inside panels | Tabs and URL bars never touch the titlebar or panel top edge |
| Z-index layers | Titlebar 40; popover/menu 50; modal 60; browser surface host 0 | Do not reuse modal z-index for menus |

Window control hover: neutral hover (`--bg-hover`); close hover uses `--status-error`.
No horizontal scroll in the shell. Long titles truncate. Tab strips scroll horizontally inside their own row.
