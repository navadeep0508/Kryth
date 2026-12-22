# KRYTH Design System Mapping

Authoritative specification: `design-system/kryth/MASTER.md` and `docs/UI_UX_SPEC.md`.

## 1. Token Mapping Table

| Semantic Role | Original KRYTH Token (`MASTER.md`) | OpenWork Token (`app/index.css`) | Final Unified KRYTH Token (Light / Dark) | Primary Components | Decision |
|---|---|---|---|---|---|
| Page Canvas | `--bg-main` (`#F5F5F7` / `#1C1C1E`) | `--dls-surface` (`var(--slate-1)`) | `#F5F5F7` / `#1C1C1E` | App shell, main canvas | Adopt KRYTH Apple baseline |
| Sidebar / Secondary Canvas | `--bg-elevated` (`#F5F5F7`) | `--dls-sidebar` (`var(--slate-2)`) | `#EBEBF0` / `#161618` | Left sidebar, rail | Adopt KRYTH neutral contrast |
| Panel / Card Surface | `--bg-panel` (`#FFFFFF` / `#2C2C2E`) | `--dls-app-bg` / `--background` | `#FFFFFF` / `#2C2C2E` | Composer, cards, modals, inspector | Adopt KRYTH surface |
| Hover Surface | `--bg-hover` (`#EBEBF0`) | `--dls-hover` (`var(--slate-3)`) | `#EBEBF0` / `#3A3A3C` | Sidebar items, list rows | Adopt KRYTH hover |
| Selected / Active Row | `--bg-selected` (`#E5E5EA`) | `--dls-active` (`var(--slate-5)`) | `#E5E5EA` / `#3A3A3C` | Active session, active tab | Adopt KRYTH selected |
| Hairline Border | `--border-default` (`#D2D2D7` / `#3A3A3C`) | `--dls-border` (`#f3f4f6` / `#262626`) | `#E5E5EA` / `#3A3A3C` | Dividers, cards, inputs | Adopt KRYTH hairline |
| Primary Text | `--text-primary` (`#1D1D1F` / `#F5F5F7`) | `--dls-text-primary` (`var(--slate-12)`) | `#1D1D1F` / `#F5F5F7` | Headings, prose, labels | Adopt KRYTH WCAG AAA |
| Secondary Text | `--text-secondary` (`#6E6E73` / `#AEAEB2`) | `--dls-text-secondary` (`var(--slate-11)`) | `#6E6E73` / `#AEAEB2` | Subtitles, metadata | Adopt KRYTH WCAG AA |
| Accent / Focus | `--kryth-brand-link` (`#0071E3` / `#0A84FF`) | `--dls-accent` (`#011627`) | `#0071E3` / `#0A84FF` | Primary links, active pills, focus rings | Adopt KRYTH Apple Blue |
| Primary CTA | `--btn-primary-bg` (`#000000` / `#FFFFFF`) | `--primary` (`#011627`) | `#1D1D1F` (`#FFFFFF` fg) / `#FFFFFF` (`#1D1D1F` fg) | Primary buttons, Send CTA | Keep crisp monochrome CTA |
| Status Success | `--status-success` (`#248A3D` / `#30D158`) | Emerald Radix tokens | `#248A3D` / `#30D158` | Bridge connected, test pass | Adopt KRYTH semantic status |
| Status Warning | `--status-warning` (`#AD5A00` / `#FF9F0A`) | Amber Radix tokens | `#AD5A00` / `#FF9F0A` | Reconnecting, approval wait | Adopt KRYTH semantic status |
| Status Error | `--status-error` (`#D70015` / `#FF453A`) | Red Radix / `--destructive` | `#D70015` / `#FF453A` | Errors, failed tools, deny | Adopt KRYTH semantic status |
| Typography Sans | `'Inter', 'SF Pro Text', 'Segoe UI', system-ui` | `@fontsource-variable/geist` | `'Geist Variable', 'Inter', 'Segoe UI', system-ui` | All UI copy | Unify clean sans |
| Typography Mono | `'JetBrains Mono', 'Cascadia Code', Consolas` | System mono | `'JetBrains Mono', 'Cascadia Code', Consolas, monospace` | Code, paths, `@eN` refs, telemetry | Unify `tabular-nums` mono |

## 2. Layout & Interaction Principles

- Keep OpenWork's clean conversation pacing, collapsible tool receipts, diff cards, modal structure, and responsive sidebar/right-pane geometry (`components/ui/*`, `components/chat/*`, `components/tools/*`, `components/markdown/*`).
- Enforce KRYTH's restrained 1px `#E5E5EA` / `#3A3A3C` borders, `tabular-nums` for token counts/timings/line numbers, zero decorative gradients or emoji labels, and accessible `:focus-visible` outlines.
