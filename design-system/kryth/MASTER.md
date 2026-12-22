# KRYTH Desktop Design System — Master Specification

## Direction (`unslop` + `frontend-design`)
- **Product:** A Windows-first AI coding IDE pairing a local workspace (files, Monaco editor, Git, PowerShell terminal, WebView2 preview) with an inspectable Python agent runtime.
- **Character:** Calm, exact, technical.
- **World:** Precision engineering instruments on clean drafting paper (`#F5F5F7` / `#FFFFFF` in light; `#1C1C1E` / `#2C2C2E` in dark).
- **Moments:** The active code/diff editor and the WebView2 element-selector inspection pane carry rich syntax/DOM detail while all surrounding chrome stays quiet.
- **Signature:** Crisp 1px hairlines, `tabular-nums` telemetry in the titlebar/status bar, keycap shortcuts (`Ctrl+K`, `Ctrl+,`), and a single live status dot for bridge/agent state.

---

## Color System (`apps/desktop/src/styles/tokens.css`)
One neutral ramp + one restrained accent (`--kryth-brand-link` `#0071E3`) + semantic status colors only for real state. No hue gradients, colored glows, or decorative shadows.

### Light Surfaces & Text (Default)
| Role | Token | Value |
|---|---|---|
| Page Canvas | `--bg-main` / `--kryth-bg-page` | `#F5F5F7` |
| Elevated Chrome (TopBar / StatusBar) | `--bg-elevated` / `--kryth-bg-elevated` | `#F5F5F7` |
| Panel / Card Surface | `--bg-panel` / `--kryth-bg-panel` | `#FFFFFF` |
| Hover / Active Row | `--bg-hover` / `--bg-selected` | `#EBEBF0` / `#E5E5EA` |
| Hairline Border | `--border-default` / `--border-strong` | `#D2D2D7` / `#B8B8BF` |
| Primary Text | `--text-primary` | `#1D1D1F` (WCAG AAA on `#FFFFFF`) |
| Secondary Text | `--text-secondary` | `#6E6E73` (WCAG AA ≥ 4.5:1) |
| Muted Meta Text | `--text-muted` | `#86868B` |
| Primary CTA | `--btn-primary-bg` / `--btn-primary-fg` | `#000000` / `#FFFFFF` |
| Single Accent | `--kryth-brand-link` | `#0071E3` |

### Dark Surfaces & Text
| Role | Token | Value |
|---|---|---|
| Page Canvas | `--bg-main` | `#1C1C1E` |
| Panel / Card Surface | `--bg-panel` | `#2C2C2E` |
| Hairline Border | `--border-default` | `#3A3A3C` |
| Primary Text | `--text-primary` | `#F5F5F7` |
| Secondary Text | `--text-secondary` | `#AEAEB2` |
| Primary CTA | `--btn-primary-bg` / `--btn-primary-fg` | `#FFFFFF` / `#1D1D1F` |
| Single Accent | `--kryth-brand-link` | `#0A84FF` |

### Semantic Status
- **Success / Connected:** `--status-success` (`#248A3D` / `#30D158`)
- **Warning / Connecting / Reconnecting:** `--status-warning` (`#AD5A00` / `#FF9F0A`)
- **Error / Risk:** `--status-error` (`#D70015` / `#FF453A`)

---

## Typography Scale & Rules
- **UI Sans:** `'Inter', 'SF Pro Text', 'Segoe UI', system-ui, sans-serif` (`--font-sans`)
- **Display:** `'Inter', 'SF Pro Display', 'Segoe UI', system-ui, sans-serif` (`--font-display`)
- **Monospace (Code, paths, telemetry, keycaps):** `'JetBrains Mono', 'Cascadia Code', Consolas, monospace` (`--font-mono`)
- **Weights:** `400` (regular), `500` (medium), `600` (semibold) — never 700–900 headings.
- **Casing:** Sentence case across navigation, headers, and controls; avoid wide-tracked ALL-CAPS eyebrows.
- **Figures:** Always apply `tabular-nums` to token counts, percentages, line numbers, and timestamps.

---

## Spacing, Radius & Layout Proportions
- **Grid:** Strict 4px grid (`4, 8, 12, 16, 20, 24, 32`). Avoid arbitrary off-grid margins/paddings.
- **Chrome Heights:** TopBar `40px`, Center/Dock Toolbar `32–36px`, StatusBar `24px`, IconRail `48px` (`--rail-width`), Left Sidebar `240px`, Right Agent Pane `380–420px` (resizable `320–720px`).
- **Nested Radius:** Controls `6px` (`--radius-sm`), Cards `8px` (`--radius-md`), Modals/Shells `12px` (`--radius-lg`), Badges/Chips `9999px` (`--radius-full`) only for compact tags/status pills.
- **Iconography:** Single Lucide line icon set (`1.5–1.75` stroke), `14–16px` in toolbars, `18px` in IconRail, zero emojis in UI labels.

---

## Interaction, Accessibility & Motion Rules
1. **Keyboard & Focus:** Every interactive button, tab, and input uses `:focus-visible` (`2px solid var(--kryth-border-focus)`), never `outline-none` without replacement.
2. **No Dead Controls:** Every control maps to a real action or displays an explicit disabled/status explanation.
3. **Motion Discipline:** Transition only `color`, `background-color`, `border-color`, `opacity`, and `transform` (`110–250ms` `cubic-bezier(0.16, 1, 0.3, 1)`). Never use `transition-all`, bouncy springs, or idle `animate-pulse` on static badges. Respect `prefers-reduced-motion`.
4. **Live Telemetry & Recovery:** Bridge states (`Connected`, `Connecting`, `Reconnecting`, `Error`, `Standby`) are surfaced cleanly in `TopBar` and `StatusBar` with direct `Retry` and `Restart Bridge` recovery actions.
