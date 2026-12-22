---
name: emil-design
description: Emil Kowalski's design-engineering philosophy for UI polish, component interactions, animation decisions, and invisible details that make software feel great.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/emilkowalski/skills
  author: Emil Kowalski
  version: 1.0.0
  repository: https://github.com/emilkowalski/skills/tree/main/skills/emil-design-eng
  license-file: LICENSE
  activation-triggers: interaction, polish, press, hover, popover, tooltip, transition, keyframes, drag, component, feel, micro-interaction, ui polish
  design-role: motion-and-interaction
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Design Engineering — Emil Kowalski (KRYTH built-in)

Adapted from the official Emil Kowalski skill at https://github.com/emilkowalski/skills/tree/main/skills/emil-design-eng (MIT License). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Motion and interaction.** This skill owns press/hover states, popover origin, tooltip timing, transitions vs keyframes, clip-path techniques, and drag details. It works with `apple-design` (fluid motion, springs, reduced motion) and `find-animation-opportunities` (where to animate). It defers to `impeccable` for consistency and never adds motion that competes with the existing tokens.css motion curves.

## KRYTH design system — source of truth

KRYTH Desktop motion is defined in `apps/desktop/src/styles/tokens.css`: `--ease-out`, `--ease-in-out`, `--ease-drawer`, `--ease-spring`; durations `--duration-press` (110ms) through `--duration-sidebar` (320ms). All emil-design suggestions must extend these tokens, never invent a parallel curve set. Prefer `transform` and `opacity` (compositor-friendly); honor `prefers-reduced-motion`.

## Core philosophy

- **Taste is trained, not innate.** Study why the best interfaces feel the way they do. Reverse-engineer animations. Inspect interactions.
- **Unseen details compound.** When a feature functions exactly as someone assumes, they proceed without a second thought. That is the goal.
- **Beauty is leverage.** Good defaults and good animations are real differentiators.

## The animation decision framework

Before writing any animation, answer in order:

**1. Should this animate at all?** How often will a user see it?
| Frequency | Decision |
|---|---|
| 100+ times/day (keyboard shortcuts, command palette) | **No animation. Ever.** |
| Tens of times/day (hover, list navigation) | Remove or drastically reduce |
| Occasional (modals, drawers, toasts, settings) | Standard animation |
| Rare / first-time (onboarding, empty states, success) | Can add delight |

**Never animate keyboard-initiated actions.** Repeated hundreds of times daily, animation makes them feel slow.

**2. What is the purpose?** Valid: feedback, spatial consistency, state indication, preventing jarring change, explanation, delight (rare only). "It looks cool" is not valid.

**3. What easing?** Entering → `ease-out` (starts fast, feels responsive). On-screen movement → `ease-in-out`. Hover/color → `ease`. Constant motion → `linear`. Default → `ease-out`. **Never `ease-in` for UI.** Use custom curves:
- `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`
- `--ease-in-out: cubic-bezier(0.77, 0, 0.175, 1)`
- `--ease-drawer: cubic-bezier(0.32, 0.72, 0, 1)`

**4. How fast?** Press feedback 100–160ms; tooltips/popovers 125–200ms; dropdowns 150–250ms; modals/drawers/sheets 200–500ms; marketing can be longer. UI stays under 300ms.

## Component building principles

- **Buttons must feel responsive:** `transform: scale(0.97)` on `:active`, `transition: transform 160ms var(--ease-out)`.
- **Never animate from `scale(0)`:** start from `scale(0.95)` with `opacity: 0`.
- **Popovers are origin-aware:** scale from their trigger (`transform-origin` at the trigger). Modals stay centered.
- **Tooltips:** delay before appearing; once one is open, adjacent tooltips open instantly with no animation.
- **Use CSS transitions over keyframes** for interruptible UI. Keyframes restart from zero; transitions retarget smoothly.
- **Use `@starting-style`** to animate entry without JavaScript where browser support allows.
- **Use blur to mask imperfect transitions** (under 20px).

## CSS transform mastery

- `translateY` percentages are relative to the element's own size — use `translateY(100%)` to hide a drawer/toast regardless of height.
- `scale()` scales children too (font, icons, content scale proportionally).
- Set `transform-origin` to match where the trigger lives for origin-aware interactions.

## clip-path for animation

`clip-path: inset(top right bottom left)` reveals/hides from a side. Use for hold-to-delete overlays and tab color transitions. Never `scale(0)` entry.

## Gesture and drag interactions

- Momentum-based dismissal: `Math.abs(distance) / elapsedTime`; if velocity > ~0.11, dismiss regardless of distance.
- Damping at boundaries (progressive resistance, not hard stops).
- Pointer capture (`setPointerCapture`) so dragging continues when the pointer leaves the element.
- Ignore additional touch points after the initial drag begins.

## Performance rules

- Only animate `transform` and `opacity` (skip layout/paint, run on GPU).
- CSS variables on a parent recalc styles for all children — update `transform` directly on the element instead.
- CSS animations of `transform`/`opacity` run on the compositor; use CSS for predetermined animations, JS for dynamic/interruptible ones.
- Web Animations API for programmatic CSS animations (hardware-accelerated, interruptible).

## Accessibility

- `prefers-reduced-motion`: fewer and gentler animations, not zero. Keep opacity/color transitions that aid comprehension; remove movement.
- Gate hover animations behind `@media (hover: hover) and (pointer: fine)`.

## Review checklist (markdown table)

| Issue | Fix |
|---|---|
| `transition: all` | `transition: transform 200ms var(--ease-out)` |
| `scale(0)` entry | Start from `scale(0.95)` with `opacity: 0` |
| `ease-in` on UI element | Switch to `ease-out` or custom curve |
| `transform-origin: center` on popover | Set to trigger location (modals exempt — centered) |
| Animation on keyboard action | Remove entirely |
| Duration > 300ms on UI element | Reduce to 150–250ms |
| Hover animation without media query | Add `@media (hover: hover) and (pointer: fine)` |
| Keyframes on rapidly-triggered element | Use CSS transitions |

## Attribution

Source: Emil Kowalski, "Design Engineering" agent skill, https://github.com/emilkowalski/skills/tree/main/skills/emil-design-eng. MIT License — see LICENSE in this folder.
