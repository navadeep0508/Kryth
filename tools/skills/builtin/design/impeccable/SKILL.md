---
name: impeccable
description: Professional design language for UI consistency, visual hierarchy, typography, layout, and interface polish; craft review and audit.
license: Apache-2.0
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/pbakaus/impeccable
  author: Paul Bakaus
  version: 1.0.0
  repository: https://github.com/pbakaus/impeccable/tree/main/skill
  license-file: LICENSE
  activation-triggers: polish, consistency, hierarchy, typography, layout, audit, critique, visual review, refine, craft, impeccable
  design-role: consistency-and-polish
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Impeccable (KRYTH built-in)

Adapted from the official Paul Bakaus impeccable skill at https://github.com/pbakaus/impeccable/tree/main/skill (Apache License 2.0). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Consistency and polish.** This skill owns cross-interface consistency, visual hierarchy, typography, layout, and the final quality pass before shipping. It defers to `frontend-design` for art direction and `taste` for visual calls, then hardens the result so every surface reads as one coherent system. Never let it generate a competing design system — it audits against the existing tokens.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System in `apps/desktop/src/styles/tokens.css` (light default, dark mode, neutral black/white/gray palette, Inter/SF Pro typography, 4px spacing grid, radius 4px–16px, motion 110ms–320ms). All polish decisions must map to these tokens. If impeccable suggests a value outside the system, treat it as a proposal to confirm with the user.

## Core principles

- **Finish the job.** No hedging, no shortcuts: the deliverable is complete, except assets the user must provide. Production-grade code, a clear point of view, deep grasp of what the client and its users need, exceptional craft.
- **The brief wins.** Honor pinned aesthetics, eras, materials, fonts, and palettes even when they conflict with a saturated-pattern warning. Redirecting a clear brief toward your own taste is failure.
- **Refinement preserves; redesign replaces.** Refinement keeps the incumbent identity, behavior, copy, and everything outside scope. Ask before replacing factual copy or adding claims. Redesign keeps product truth, content, function, native affordances, and constraints, but treats the old look as evidence and anti-reference.

## Modes — choose from the surface, not the product

- **Persuade:** the visitor decides and acts (landing pages, marketing, pricing).
- **Operate:** the visitor completes a task (apps, dashboards, tools); scanability, consistency, and the real usage scene lead. **KRYTH's Settings, Chat, Editor, Terminal, and Skills Hub are Operate surfaces** — scanability and consistency lead here.
- **Read:** the visitor understands something (docs, articles); structure for comprehension first.
- **Experience:** the visitor is inside the work (portfolios, galleries); the artifact leads and chrome recedes.

## Commands

Use these to scope the work: `shape` (plan UX/UI before code), `critique` (UX design review with heuristic score), `audit` (accessibility, performance, responsive checks), `polish` (final quality pass), `bolder` / `quieter` (amplify or tone down), `distill` (strip to essence), `harden` (production errors, i18n, edge cases), `typeset` (typography and fonts), `layout` (spacing, rhythm, hierarchy), `colorize` (strategic color), `adapt` (devices and screen sizes), `animate` (purposeful motion — hands off to `emil-design` / `apple-design`).

## Craft floor — read before any UI edit

- Verify by looking at the rendered result at the sizes it ships at.
- Batch checks: fix what one look shows before looking again.
- Keep one system: one button pair, one card style, one radius scale, one link look; two boxes deep at most; one heading scale.
- Text contrast must meet WCAG 2.2 AA; heading scale uses weight + size + leading as a set, not size alone.
- Interactive elements need visible focus (`:focus-visible`), never `outline-none` without a replacement.
- Buttons need a press state (`transform: scale(0.97)` on `:active`, 100–160ms).
- Popovers scale from their trigger (`transform-origin` at the trigger); modals stay centered.
- Never animate from `scale(0)`; start from `scale(0.95)` with `opacity: 0`.
- Only animate `transform` and `opacity` (compositor-friendly); honor `prefers-reduced-motion`.
- Durations: press feedback 100–160ms; tooltips/popovers 125–200ms; dropdowns 150–250ms; modals/drawers 200–500ms; UI stays under 300ms.

## Review format (required)

When reviewing UI code, use a markdown table with Before / After / Why columns:

| Before | After | Why |
| --- | --- | --- |
| `transition: all 300ms` | `transition: transform 200ms var(--ease-out)` | Specify exact properties; avoid `all` |
| `transform: scale(0)` | `transform: scale(0.95); opacity: 0` | Nothing appears from nothing |
| No `:active` state on button | `transform: scale(0.97)` on `:active` | Buttons must feel responsive to press |

## Accessibility and responsive behavior

- Honor `prefers-reduced-motion` (replace slides/springs with opacity cross-fades); `prefers-reduced-transparency` (solidify translucent surfaces); `prefers-contrast: more` (near-solid backgrounds with defined borders).
- Semantic HTML before ARIA; icon-only buttons need `aria-label`; form controls need `<label>` or `aria-label`; images need `alt`; async updates need `aria-live="polite"`.
- Headings hierarchical `<h1>`–`<h6>`; include a skip link to main content; `scroll-margin-top` on heading anchors.
- Full-bleed layouts need `env(safe-area-inset-*)`; avoid unwanted scrollbars; `touch-action: manipulation`.

## Attribution

Source: Paul Bakaus, "Impeccable" agent skill, https://github.com/pbakaus/impeccable/tree/main/skill. Apache License 2.0 — see LICENSE in this folder.
