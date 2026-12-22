# KRYTH Theme System Architecture

## Single Source of Truth

- `apps/desktop/src/app/theme.ts` manages `ThemeMode` (`"light" | "dark" | "system"`) and `ResolvedThemeMode` (`"light" | "dark"`), persisted under `localStorage["kryth_theme"]`.
- `apps/desktop/public/theme-init.js` runs before React mounts to set `data-theme`, `.dark`, `colorScheme`, and root `backgroundColor` without a flash of the wrong theme.
- `apps/desktop/index.html` styles the pre-paint boot splash in both light and dark modes.
- `bootstrapTheme()` registers `storage` and `prefers-color-scheme` listeners once (idempotent) and calls `getCurrentWindow().setTheme(resolved)` when running in Tauri.

## Semantic Token Layers (`apps/desktop/src/styles/tokens.css`)

Both `:root` (Light) and `:root[data-theme="dark"], .dark` (Dark) define matching semantic tokens:
- Canvas & surfaces: `--bg-main`, `--bg-subtle`, `--bg-sidebar`, `--bg-elevated`, `--bg-panel`, `--bg-hover`, `--bg-selected`
- Borders & text: `--border-default`, `--border-strong`, `--text-primary`, `--text-secondary`, `--text-muted`
- Brand & status: `--kryth-brand-link`, `--kryth-border-focus`, `--status-{success,warning,error}*`, `--btn-primary-{bg,fg}`
- shadcn/ui & DLS aliases: `--background`, `--foreground`, `--card`, `--popover`, `--primary`, `--secondary`, `--muted`, `--border`, `--input`, `--sidebar*`, `--dls-*`
- Elevation & diff: `--shadow-{xs,sm,composer,popover}`, `--diff-{add,remove}-{bg,fg}`
- affectUI aliases: `--aui-*`

## Component Synchronization

- `KrythMarkdown.tsx`: switches Shiki theme between `github-light` and `github-dark` via `subscribeToTheme`.
- `KrythTerminalView.tsx`: updates xterm `term.options.theme` live via `subscribeToTheme`.
- `KrythSettingsView.tsx` & `ThemeSetup.tsx`: drive `setThemeMode()` directly.
- WebView2 browser pages: third-party content is intentionally untouched; only KRYTH chrome uses semantic tokens.
