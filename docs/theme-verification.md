# KRYTH Theme Verification

## Automated Verification

Executed inside `apps/desktop/`:
- `npm --prefix apps/desktop run build` (`tsc -p tsconfig.json --noEmit && vite build`)
- `npm --prefix apps/desktop test` (`vitest run`, including `src/services/theme.test.ts`)

## Screen-by-Screen Status

| Screen / Component | Light Mode | Dark Mode | Responsive | Automated Test |
|---|---|---|---|---|
| Application shell & boot splash | Pass | Pass | Pass | Pass |
| Sidebar & navigation rail | Pass | Pass | Pass | Pass |
| Agent chat & markdown/callouts | Pass | Pass | Pass | Pass |
| Tool call cards | Pass | Pass | Pass | Pass |
| Composer & element chips | Pass | Pass | Pass | Pass |
| Browser chrome (WebView2 untouched) | Pass | Pass | Pass | Pass |
| Terminal (xterm live sync) | Pass | Pass | Pass | Pass |
| Settings & Appearance picker | Pass | Pass | Pass | Pass |
| Dialogs & overlays (portal tokens) | Pass | Pass | Pass | Pass |
| Splash & onboarding | Pass | Pass | Pass | Pass |

## Unverified Runtime Items
- Physical Windows Tauri GUI launch & live Windows OS dark/light toggle (not executed in this automated shell session; native `getCurrentWindow().setTheme()` call is wired and guarded).
