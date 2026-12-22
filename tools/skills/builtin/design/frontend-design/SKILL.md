---
name: frontend-design
description: Distinctive, intentional visual design, art direction, and React/Tailwind implementation that avoids generic AI aesthetics.
license: Apache-2.0
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/anthropics/skills
  author: Anthropic
  version: 1.0.0
  repository: https://github.com/anthropics/skills/tree/main/skills/frontend-design
  license-file: LICENSE
  activation-triggers: design, redesign, ui, frontend, landing page, dashboard, typography, layout, visual, premium, art direction, distinctive
  design-role: art-direction
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Frontend Design (KRYTH built-in)

Adapted from the official Anthropic skill at https://github.com/anthropics/skills/tree/main/skills/frontend-design (Apache License 2.0). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Art direction.** When a task calls for a distinctive visual identity, run this skill first. It defines the compact token system (color, type, layout, principles) and reviews the plan against the brief before any code is written. Do not let it compete with `impeccable` (consistency/polish) or `taste` (visual decisions) — this skill owns the *direction*; those skills own the *refinement*.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System, defined in `apps/desktop/src/styles/tokens.css`. This is the single source of truth for:

- Light mode as default, dark mode via `class="dark"` on `<html>`.
- Neutral black, white and gray palette (`#1D1D1F`, `#000000`, `#F5F5F7`, `#D2D2D7`, `#E5E5EA`).
- Brand: `#000000` primary, `#0071E3` accent/focus.
- Typography: Inter / SF Pro, 10px–20px scale, weights 400/500/600/700.
- Spacing: 4px grid (`--space-0` … `--space-12`).
- Radius: 4px–16px (`--radius-xs` … `--radius-full`).
- Motion: restrained, 110ms–320ms, `ease-out` / `ease-in-out` / `ease-drawer` curves.

**Preserve these tokens.** Do not introduce random colors, unnecessary gradients, excessive glassmorphism, glowing effects, or generic AI dashboard layouts. If a design decision conflicts with an existing token, prefer the existing token and note the conflict.

## Ground your designs in the subject matter

Before designing, identify the product or subject matter, its audience, and its primary job. KRYTH is a desktop AI coding IDE (Tauri + React + TypeScript, Python agent sidecar). Design for developers: dense information, keyboard-first, monospace for code, restrained chrome, immediate feedback. Confirm the design direction with the user before building.

## Design principles

- **The hero is the first thing viewers see.** Open with the most characteristic thing in the subject's world: a headline, an image, an animation, a live demo, or an interactive moment. A big number with a small label and a gradient accent is the default treatment — only use it if truly justified.
- **Typography carries personality.** Use one type family, or two that are clearly distinct. Set a clear type scale with intentional weights, widths, and spacing. Default to line lengths under 80 characters.
- **Avoid AI-generated tells:** accenting a single word in a headline, ALL-CAPS labels, unnecessary typographic labels above content, numbered markers (01/02/03) unless the content is a sequence, identical rounded cards with the same soft shadow, gradient washes as decoration, tracked-out ALL-CAPS eyebrow labels, meta strings joined with middle dots.
- **Use non-user-triggered motion sparingly.** One orchestrated moment lands better than scattered effects. Motion that answers a person's action (opening, expanding, confirming) is welcome when it shows what changed.
- **Write intentional copy.** Name things by what users understand ("Save changes", not "Submit"). Active voice, sentence case, no filler. Empty and error states are actionable.

## Process: plan → review against the brief → build → critique

Work in two passes:

**Pass 1 — Design plan.** Create a compact token system:
- **Color:** 4–6 named hex values for the core base palette.
- **Type:** the typefaces and their roles.
- **Layout:** one-sentence prose descriptions + ASCII wireframes; alignment guidance (left/center/justified).
- **Principles:** what makes this page unique.

**Pass 2 — Review.** Check the plan against the brief. If any part reads like a generic default you'd produce for any similar page, revise it, state what changed and why. Only then write code.

## Restraint and self-critique

Spend boldness in one place; keep everything around it quiet and disciplined. Build to a quality floor without announcing it: responsive to mobile, visible keyboard focus, reduced motion respected, visually accessible, harmonious palettes. Before finishing, remove one accessory that does not serve the brief.

## Attribution

Source: Anthropic, "Frontend Design" agent skill, https://github.com/anthropics/skills/tree/main/skills/frontend-design. Apache License 2.0 — see LICENSE in this folder.
