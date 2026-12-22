# KRYTH Desktop UI/UX & Light/Dark Theme Audit

## Scope Audited

Inspected the desktop frontend under `apps/desktop/` (`index.html`, `public/theme-init.js`, `src/app/theme.ts`, `src/app/index.css`, `src/styles/tokens.css`, `src/components/ui/*`, `src/kryth/*`, and `src-tauri/tauri.conf.json`).

## Issues Discovered & Fixed

| Area / File | Issue | Root Cause | Theme Affected | Severity | Fix Applied |
|---|---|---|---|---|---|
| `apps/desktop/src/styles/tokens.css` | Dark mode rendered identically to light mode | `:root[data-theme="dark"], .dark` block hardcoded `color-scheme: light` and `#FFFFFF` surfaces, and omitted `--background`, `--card`, `--popover`, `--sidebar*`, `--dls-*`, `--shadow-*`, `--diff-*` | Dark | Critical | Implemented complete layered dark palette (`#141416` canvas, `#18181B` sidebar, `#1C1C1E` panel, `#222226` elevated/popover, `#F5F5F7` text, `#5B92FF` focus/link, dark diff & shadow tokens) |
| `apps/desktop/public/theme-init.js` | `.dark` class missing on initial pre-paint | Script only set `data-theme`, not `classList.toggle("dark", ...)` | Dark | High | Added `.dark` class toggling and aligned `#141416` / `#FFFFFF` pre-paint backgrounds |
| `apps/desktop/index.html` | White flash on dark startup | `#kryth-boot-splash` hardcoded `#ffffff` / `#1d1d1f` / `#636366` | Dark | High | Added `html[data-theme="dark"]` rules for splash background, text, tagline, and status |
| `apps/desktop/src/app/theme.ts` | Duplicate listeners on repeated `bootstrapTheme()`; no native Tauri window theme sync | Missing `bootstrapped` guard and no `getCurrentWindow().setTheme()` call | Both | Medium | Added idempotent listener guard, root background/meta sync, and best-effort Tauri window `setTheme()` |
| `apps/desktop/src/app/index.css` | Hardcoded light colors in progress bars, inline code, table zebra stripes, and callouts | `#e8e8ea`, `#17181c`, `#F5F5F7`, `#FCFCFD`, `#EFF6FF`, `#FFFBEB`, `#FEF2F2`, `#F0FDF4`, `#F5F3FF` | Dark | High | Replaced with semantic CSS tokens and `color-mix()` surfaces |
| `apps/desktop/src/kryth/KrythMarkdown.tsx` | Shiki code blocks stayed light in dark mode | Hardcoded `SHIKI_THEME = "github-light"` | Dark | High | Subscribed to `subscribeToTheme` and switched dynamically between `github-light` and `github-dark` with theme-scoped cache keys |
| `apps/desktop/src/kryth/KrythTerminalView.tsx` | xterm terminal stayed stuck in mount-time theme after switching | Read `isDark` only once inside `useEffect` | Both | High | Subscribed to `subscribeToTheme` to update `term.options.theme` live and cleaned up on unmount |
| `apps/desktop/src/components/ui/tool-call-card-clean.tsx` | Tool call cards rendered white backgrounds inside dark mode | Hardcoded `--ui-tclc-card: #ffffff`, `--ui-tclc-code: #fafafa`, `--ui-tclc-key: rgba(0, 0, 0, 0.88)` | Dark | High | Switched to `var(--aui-surface, ...)`, `var(--aui-subtle, ...)`, and `var(--aui-ink, ...)` |

## Intentional Fixed Colors Preserved
- Modal/dialog backdrop scrims (`bg-black/30`, `bg-black/40`, etc.)
- `KrythRightPanel.tsx` HTML preview `iframe` (`bg-white` for rendering standalone HTML pages)
- Third-party webpages inside native WebView2 (never modified by KRYTH theme CSS)
