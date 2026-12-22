# KRYTH Desktop — Design System Master

Generated with `ui-ux-pro-max` (`--design-system`, density 7, variance 3, motion 3), then constrained to the KRYTH product rules: minimal light monochrome workspace, accent `#165DFF`, no purple/pink gradients, no nested cards.

## 1. Direction
- **Category:** Developer tool / desktop IDE.
- **Character:** Minimal, calm, exact, high-craft utility.
- **Reference output (verified):** Category Developer Tool / IDE; density standard (7/10); motion subtle (3/10); variance minimal (3/10). The generator proposed dark slate + run green; rejected because KRYTH is a light-only monochrome workspace with one blue accent. The accepted parts are density, minimal variance, technical clarity, and mono telemetry.
- **Mood:** drafting paper, hairlines, precise labels, one blue signal.

## 2. Palette (KRYTH constrained)
| Role | Value | Variable |
|---|---|---|
| Canvas | `#FFFFFF` | `--bg-main` |
| Subtle | `#F5F5F7` | `--bg-subtle` |
| Sidebar | `#F7F7F8` | `--bg-sidebar` |
| Panel | `#FFFFFF` | `--bg-panel` |
| Hover | `#ECECEE` | `--bg-hover` |
| Selected | `#E8F2FF` | `--bg-selected` |
| Hairline | `#E5E5EA` | `--border-default` |
| Strong hairline | `#D1D1D6` | `--border-strong` |
| Text primary | `#1D1D1F` | `--text-primary` |
| Text secondary | `#636366` | `--text-secondary` |
| Accent / focus / active | `#165DFF` | `--kryth-brand` |
| Accent hover | `#1352E0` | `--kryth-brand-hover` |
| Success | `#34C759` | `--status-success` |
| Warning | `#FF9500` | `--status-warning` |
| Error | `#FF3B30` | `--status-error` |
| Primary action | `#1D1D1F` on `#FFFFFF` | `--btn-primary-bg` |

Rules:
- No gradients for decoration. No purple/pink.
- Blue is a signal, not a fill: active nav, focus ring, running state, selected row, small bloom.
- Status color only appears on real status.

## 3. Typography
- UI / body: Geist Variable (`--font-sans`), fallback Inter / Segoe UI.
- Code / paths / keycaps: JetBrains Mono (`--font-mono`).
- Scale: 10 / 11 / 12 / 13 / 14 / 16 / 20 / hero 36.
- Weights: 400 / 500 / 600.
- Body 13px, line height 1.5. Chat text 13px–14px. Captions 11px.
- `tabular-nums` on counts and timers.

## 4. Spacing, density, radius
- 4px grid. Density 7: compact desktop rows 32–36px, panel padding 16–20px, page padding 20–28px.
- Sidebar 240px / 56px collapsed. Right panel 320–680px. Max content 768px chat, 1024px management views.
- Radius: 8px controls, 10px inner blocks, 12px panels, 16px composer, full for pills only.
- Hairlines `1px` only.

## 5. Elevation
- Flat by default. One hairline separates regions.
- Allowed shadows: composer (`--shadow-composer`), popover (`--shadow-popover`), focus bloom ring.
- No shadow on list rows or nested cards.

## 6. Component rules
### Buttons
- Primary: `#1D1D1F` bg, white text, radius 8px, height 32–36px.
- Accent: `#165DFF` only for send or one main action in a view.
- Secondary: transparent or panel bg, hairline border, neutral text.
- Icon button: 28–32px, Lucide 14–16px, stroke 1.75. Always has `aria-label` and title.
- Use `.t-press`. Never animate width or height. No hover lift on desktop list rows.

### Inputs
- Height 36px, radius 8px, `--bg-subtle`, 12–13px text.
- Focus: `:focus-visible` 2px blue ring. No `outline-none` without replacement.
- Placeholder color `--text-muted`. Labels sit above fields.

### Panels and lists
- Panel = bg + hairline + radius 12px, padding 16–20px.
- Rows = no card border; hairline dividers; row hover; selected tint.
- No nested card-in-card. Use dividers and spacing inside a single panel.
- Borderless step checklist: status glyph 14px, label 12px, optional path/meta, vertical padding 8px. Collapsed groups show one summary row.

### Empty / loading / error
- Empty: bare or framed `EmptyState`, one-line guidance, optional action.
- Loading: inline spinner + text for actions; skeleton or centered `ThinkingLoader` for content.
- Error: `role="alert"`, error text token, inline near source.
- Disabled: opacity 50%, no hover change, explanation text when non-obvious.

## 7. Motion
- Duration 120–250ms. Easing `cubic-bezier(0.22, 1, 0.36, 1)`.
- Press scale 0.97 via `.t-press`. Progress uses `.t-progress`.
- One animated item per area. No bounce easing in KRYTH-authored code.
- Always include `prefers-reduced-motion: reduce`.

## 8. Desktop shell
- Titlebar 32px, borderless (`decorations: false`), drag region separate from window buttons.
- Window controls 44px wide at right. Close hover uses error token.
- All views start below titlebar. WebView2 browser surface lives inside the right panel host, never under titlebar.
- Browser agent control: inner blue glow ring on viewport host + small "Agent controlling page" indicator.
- Right panel has one tab strip and one toolbar. No duplicate toolbar.

## 9. Accessibility
- Contrast 4.5:1 for body text. Secondary text `#636366` on white passes.
- Keyboard focus always visible. Tabs use `role="tablist"` / `role="tab"` with `aria-selected`.
- Icon-only controls need `aria-label`. Live status uses `aria-live` where relevant.
- Touch targets 28px minimum on desktop; 36px for primary controls.
- Respect reduced motion; no hover-only actions.

## 10. Anti-patterns (must not ship)
- Purple/pink AI gradients, gradient text, tiled decorative grid.
- Nested bordered cards, double toolbars, duplicate tab strips.
- Wide-tracked all-caps eyebrows as decoration.
- Raw hex colors in components where a token exists.
- Dead buttons, `outline-none` without focus, emoji as icons.
- Bounce easing in authored code.
