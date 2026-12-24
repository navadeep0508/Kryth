# KRYTH Desktop — Design System

**Scope:** Light-only desktop product (`apps/desktop/src/`).  
**Philosophy:** Calm, neutral-first, typography-and-spacing-driven desktop utility. Blue (`#165DFF`) is reserved strictly for primary actions, active selection, focus rings, and meaningful progress/running states.

---

## 1. Color System

| Token | Value | Role |
|---|---|---|
| `--bg-main` | `#FFFFFF` | Main workspace canvas, cards, modals |
| `--bg-sidebar` | `#F9FAFB` | Navigation rail & secondary sidebars |
| `--bg-subtle` | `#F2F3F5` | Secondary surface, inputs, code headers, subtle fills |
| `--bg-hover` | `#F2F3F5` | Interactive hover surface |
| `--bg-selected` | `#EEF4FF` | Selected nav item, active row tint |
| `--border-default` | `#E5E6EB` | 1px hairline borders and dividers |
| `--border-strong` | `#D0D4DC` | Hover/focus border emphasis |
| `--text-primary` | `#111827` | Headings, primary copy, active labels |
| `--text-secondary` | `#454D5F` | Supporting text, descriptions, inactive nav |
| `--text-muted` | `#6B7280` | Metadata, placeholders, timestamps, captions |
| `--kryth-brand` | `#165DFF` | Primary CTA, focus ring, running indicator |
| `--kryth-brand-hover` | `#0E4FD8` | Primary CTA hover |
| `--kryth-brand-subtle` | `#EEF4FF` | Subtle accent background for active selection |
| `--status-success` | `#16A34A` | Connected / verified dot & icon |
| `--status-success-text` | `#15803D` | Success label text |
| `--status-success-bg` | `#F0FDF4` | Success banner fill |
| `--status-warning` | `#D97706` | Warning / reconnecting indicator |
| `--status-warning-text` | `#B45309` | Warning label text |
| `--status-warning-bg` | `#FFFBEB` | Warning banner fill |
| `--status-error` | `#DC2626` | Error / destructive indicator |
| `--status-error-text` | `#B91C1C` | Error label text |
| `--status-error-bg` | `#FEF2F2` | Error banner fill |

### Blue Restraint Rules
- **Allowed:** Primary submit/continue CTAs, keyboard `:focus-visible` outlines, active nav/tab selection, active running/progress state, links.
- **Disallowed:** Decorative blue icons in settings/empty states, blue backgrounds on static sections, blue borders on resting cards, ambient radial blue glows.

---

## 2. Typography

- **UI / Sans:** `"Geist Variable", "Inter", "Segoe UI", system-ui, sans-serif`
- **Monospace:** `"JetBrains Mono", "Cascadia Code", Consolas, monospace`

| Role | Size | Weight | Line Height | Tracking |
|---|---|---|---|---|
| Hero Display (`h1` Home) | `28px–30px` | `600` | `1.15` | `-0.025em` |
| Page Title (`h1` Management) | `18px` | `600` | `1.3` | `-0.015em` |
| Section Heading (`h2`) | `14px` | `600` | `1.35` | `-0.01em` |
| Body Default | `13px` | `400` | `1.5` | `normal` |
| Secondary / Control | `12px` | `400 / 500` | `1.45` | `normal` |
| Metadata / Caption | `11px` | `400 / 500` | `1.4` | `normal` |
| Micro Label | `10px` | `600` | `1.3` | `0.02em` |
| Code / File Paths | `12px` | `400` | `1.5` | `normal` |

Use `.tabular-nums` on all counters, token metrics, durations, and step indices.

---

## 3. Spacing & Layout Scale

- **Base grid:** `4px` (`4, 8, 12, 16, 20, 24, 32`)
- **Sidebar:** `240px` expanded (`180px–320px` resizable), `56px` collapsed
- **Right Panel:** `320px–680px` resizable
- **Header / Toolbar height:** `40px` (`h-10`) or `44px` (`h-11`)
- **Compact row height:** `32px` (`h-8`)
- **Standard control height:** `32px` (`h-8`, `sm`) or `36px` (`h-9`, `default`)
- **Page horizontal padding:** `24px` (`px-6`)

---

## 4. Visual Language (Borders, Radii, Shadows, Icons)

- **Borders:** `1px solid #E5E6EB` (`--border-default`). Flat hierarchy; avoid nested card-in-card borders. Use `divide-y divide-[var(--border-default)]` for lists inside a single container.
- **Radius scale:**
  - `6px` (`rounded-[6px]`): Buttons, inputs, small controls, list items, badges
  - `8px` (`rounded-[8px]`): Cards, dropdowns, code blocks, panels
  - `12px` (`rounded-[12px]`): Modals, dialogs, composer shell
  - `9999px` (`rounded-full`): Status dots (`size-1.5` / `size-2`) and circular Send/Stop action button only
- **Shadows:**
  - Resting surfaces & cards: `none` (hairline border only)
  - Composer focus / elevated shell: `--shadow-composer` (subtle, tight)
  - Popovers & modals: `--shadow-popover`
- **Icons:** Lucide icons exclusively; `14px` (`size-3.5`) or `16px` (`size-4`), `strokeWidth={1.75}` (`2` when active).
- **Motion:** `150ms–250ms` `cubic-bezier(0.22, 1, 0.36, 1)`. Honor `prefers-reduced-motion: reduce`.

---

## 5. Core Component Specifications

- **Primary Button:** `bg-[#165DFF]` (or `#111827` for secondary-primary neutral actions), white text, `rounded-[6px]`, hover `#0E4FD8`, `h-8` (`sm`) or `h-9` (`default`).
- **Secondary / Outline Button:** `bg-[#FFFFFF]`, `border-[#E5E6EB]`, `text-[#111827]`, hover `bg-[#F2F3F5]`, `rounded-[6px]`.
- **Ghost Button:** `bg-transparent`, `text-[#454D5F]`, hover `bg-[#F2F3F5] text-[#111827]`, `rounded-[6px]`.
- **Input / Textarea:** `bg-[#FFFFFF]` or `bg-[#F2F3F5]`, `border-[#E5E6EB]`, `rounded-[6px]`, `12.5px–13px`, `:focus-visible` 2px `#165DFF` ring.
- **Tabs:** Clean underline or compact `rounded-[6px]` segmented surface (`#F2F3F5` active bg, `#111827` medium text) without pill clutter.
- **Scrollbars:** `6px` thin, `#D0D4DC` thumb, transparent track.
