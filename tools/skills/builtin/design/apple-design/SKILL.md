---
name: apple-design
description: Apple's approach to interface design and fluid, physical motion translated for the web — gestures, springs, transitions, materials, typography, and reduced motion.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/emilkowalski/skills
  author: Emil Kowalski
  version: 1.0.0
  repository: https://github.com/emilkowalski/skills/tree/main/skills/apple-design
  license-file: LICENSE
  activation-triggers: apple, fluid, motion, spring, gesture, drag, swipe, sheet, transition, material, translucency, typography, reduced motion, physical
  design-role: motion-and-interaction
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Apple Design (KRYTH built-in)

Adapted from the official Emil Kowalski skill at https://github.com/emilkowalski/skills/tree/main/skills/apple-design (MIT License). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Fluid motion and interaction.** This skill owns Apple-style fluid interfaces: springs, gesture-driven UI, drag/swipe/sheet interactions, momentum and interruptible transitions, translucent materials and depth, typography (optical sizing, tracking, leading), and reduced motion. It works with `emil-design` (interaction polish) and `find-animation-opportunities` (where to animate). KRYTH's tokens.css already encodes restrained Apple-style motion — this skill refines within it, never adds a parallel motion system.

## KRYTH design system — source of truth

KRYTH Desktop motion is defined in `apps/desktop/src/styles/tokens.css`: `--ease-out`, `--ease-in-out`, `--ease-drawer`, `--ease-spring`; durations `--duration-press` (110ms) through `--duration-sidebar` (320ms). All apple-design suggestions must extend these tokens. Light mode is default; dark mode via `class="dark"`. Neutral palette, restrained glass (`--kryth-material-popover: rgba(255,255,255,0.88)`), subtle borders.

## Core idea

An interface feels alive when motion starts from the current on-screen value, inherits the user's velocity, projects momentum forward, and can be grabbed and reversed at any instant. Springs are the tool — inherently interruptible and velocity-aware.

Apple frames design as serving four human needs: safety/predictability, understanding, achievement, and joy.

## 1. Response — kill latency

- Respond on pointer-down, not on release (highlight a button the instant it's pressed).
- Be vigilant about every latency: audit debounces, artificial timers, transition waits, ~300ms tap delay.
- Feedback must be continuous during the interaction, not just at the end.
```css
.button:active {
  transform: scale(0.97);
  transition: transform 100ms ease-out;
}
```

## 2. Direct manipulation — 1:1 tracking

When the user drags, content stays glued to the finger, respecting where they grabbed it. Use Pointer Events with `setPointerCapture`; track a short velocity/position history (last few pointermove events), not just the current point.

## 3. Interruptibility — the single most important principle

Every animation must be interruptible and redirectable at any moment.
- Never lock out input during a transition.
- Always animate from the *presentation* (current/live) value, never the target. On interrupt, read the live on-screen transform and start from there.
- Avoid CSS transitions and `@keyframes` for gesture-driven motion — they can't be smoothly grabbed/reversed mid-flight. Springs animate from the current value by default.
- When a gesture reverses, blend velocity — don't hard-cut it.
- Decompose 2D motion into independent X and Y springs.

## 4. Behavior over animation — use springs

A pre-scripted fixed-duration animation can't respond to new input. A spring can. Reach for springs for anything a user can touch.

Apple replaced mass/stiffness/damping with damping ratio + response:
- **Damping ratio** — overshoot. `1.0` = critically damped, no bounce. `< 1.0` = overshoots. Lower = bouncier.
- **Response** — how quickly the value reaches the target, in seconds. Not duration — a spring has no fixed duration.

Defaults:
| Interaction | Damping | Response |
|---|---|---|
| Move / reposition | 1.0 | 0.4 |
| Rotation | 0.8 | 0.4 |
| Drawer / sheet | 0.8 | 0.3 |

Start most UI at damping `1.0` (critically damped). Add bounce (`~0.8`) only when the gesture carried momentum (a flick, throw, drag release).

```js
animate(el, { y: 0 }, { type: 'spring', bounce: 0, duration: 0.4 });
animate(el, { y: target }, { type: 'spring', bounce: 0.2, duration: 0.4 });
```

## 5. Velocity handoff — seam between drag and animation

When a gesture ends, the animation continues at the finger's exact velocity. Pass release velocity as the spring's initial velocity (normalize relative to remaining distance if needed: `gestureVelocity / (target − current)`).

## 6. Momentum projection — animate to where the gesture is going

Project the resting position (like scroll deceleration), then snap to the nearest target:
```js
function project(initialVelocity, decelerationRate = 0.998) {
  return (initialVelocity / 1000) * decelerationRate / (1 - decelerationRate);
}
const projectedEndpoint = currentPosition + project(releaseVelocity);
const target = nearestSnapPoint(projectedEndpoint);
animateSpringTo(target, { velocity: releaseVelocity });
```

## 7. Spatial consistency — symmetric paths, anchored origins

- Enter and exit along the same path (panel slides in from right, dismisses to the right).
- Anchor interactions to their source (menu/popover/sheet originates from the trigger; `transform-origin` at the trigger).

## 8. Hint in the direction of the gesture

Intermediate motion telegraphs where things are going — grow toward the finger, not just interpolate.

## 9. Rubber-banding — soft boundaries

At an edge, resist progressively instead of stopping hard. Damping increases the further past the boundary.

## 10. Gesture design details (feel checklist)

- Tap: highlight on pointer-down (instant), commit on pointer-up. ~10px hysteresis/hit padding; cancel-by-dragging-away.
- Drag/swipe: small movement threshold (~10px) before committing; then track 1:1.
- Detect all plausible gestures in parallel from the first move; cancel losers once intent is clear.
- Minimize disambiguation delays (double-tap delays single taps).

## 11. Frame-level smoothness

Smoothness is what's in the frames, not just the frame rate. Fast motion: subtle motion blur/stretch. `requestAnimationFrame` is the display-synced clock. Animate only compositor-friendly properties (`transform`, `opacity`); add `will-change` only after measuring a shift or dropped frames.

## 12. Materials and depth — translucency conveys hierarchy

- Build nav/toolbars/sheets as translucent layers (`backdrop-filter: blur()` + semi-transparent background), content scrolling underneath.
- Material weight encodes hierarchy; never stack a light translucent surface on another.
- Bigger surfaces = thicker (stronger blur + deeper shadow). Context-aware shadow: heavier over busy content, lighter over plain.
- Dim to focus (modal + scrim, push background back/down); separate to keep flow (translucent panel, no scrim).
- Vibrancy keeps text legible over changing backgrounds (higher contrast, slightly heavier weight, small letter-spacing bump).
- Scroll edge effects, not hard dividers; fade a small blur/gradient mask where content meets floating chrome.
- Materialize, don't just fade: animate blur radius and scale together on enter/exit.
```css
.toolbar {
  background: rgba(255, 255, 255, 0.6);
  backdrop-filter: blur(20px) saturate(180%);
  border-top: 1px solid rgba(255, 255, 255, 0.4);
}
```

## 13. Multimodal feedback — motion + sound + haptics

- Causality: trigger on the actual causal event; match character to the action's physicality.
- Harmony: visual, sound, and haptic fire on the same frame.
- Utility: feedback only where it earns its place (success, error, commit, snap). Over-feedback trains users to ignore all of it.

## 14. Reduced motion and accessibility

Respond to three signals:
- `prefers-reduced-motion: reduce` — replace slides/springs/parallax with short opacity cross-fades or static transitions; drop elastic/overshoot; keep opacity/color changes that aid comprehension.
- `prefers-reduced-transparency: reduce` — frostier/solid surfaces (raise background opacity, drop blur).
- `prefers-contrast: more` — near-solid backgrounds with defined contrasting border.
- Avoid full-viewport moving backgrounds, slow looping oscillations (~0.2 Hz), abrupt brightness jumps.
```css
@media (prefers-reduced-motion: reduce) {
  .sheet { transition: opacity 200ms ease; transform: none !important; }
}
@media (prefers-reduced-transparency: reduce) {
  .toolbar { background: white; backdrop-filter: none; }
}
```

## 15. Typography — optical sizing, tracking, leading

- Tracking is size-specific, never one value for all sizes: large display text wants negative tracking; small text wants slightly positive. Tighten headings, leave body near `0`.
- Leading tracks size inversely: tight on large headings, looser on body.
- Build hierarchy from weight + size + leading as a set; emphasize with weight.
- Respect the user's text-size setting; scale layout with text (`rem`/`em`, not fixed px).
- Default to the platform system font before a custom face.
```css
:root { font: 100%/1.5 system-ui, sans-serif; }
.display {
  font-size: clamp(2rem, 5vw, 4rem);
  line-height: 1.05;
  letter-spacing: -0.02em;
  font-optical-sizing: auto;
}
```

## 16. Design foundations — eight principles

1. **Purpose:** decide what *not* to build.
2. **Agency:** keep people in control; forgiveness — easy undo, confirmations only for destructive irreversible actions.
3. **Responsibility:** act in the user's interest; privacy and safety; anticipate misuse.
4. **Familiarity:** build on what people know; consistency — things that look the same behave the same and live in the same place.
5. **Flexibility:** adapt to platform, context, and abilities; let people personalize.
6. **Simplicity — not minimalism:** strip the unnecessary; concise and clear; show the common path first.
7. **Craft:** uncompromising attention to detail; every spacing/timing/alignment value deliberate.
8. **Delight:** the result of getting the other seven right, not confetti tacked on top.

## Quick reference

| Need | Technique | Concrete value |
|---|---|---|
| Default UI spring | Critically damped, no overshoot | damping 1.0, response 0.3–0.4 |
| Momentum / flick spring | Under-damped, slight bounce | damping ~0.8, response 0.3–0.4 |
| Gesture → spring velocity | Hand off release velocity | `gestureVelocity / (target − current)` |
| Flick landing point | Project momentum | `current + (v/1000)·d/(1−d)`, `d ≈ 0.998` |
| Interrupt cleanly | Start from presentation (live) value | read on-screen transform |
| Avoid reversal "brick wall" | Carry velocity through re-target | spring that blends velocity |
| Boundary | Rubber-band, don't hard-stop | progressive resistance |
| Translucent chrome | `backdrop-filter` layer | content scrolls under |
| Type tracking | Size-specific, never fixed | tighten large text (`-0.02em`), body near `0` |

## Attribution

Source: Emil Kowalski, "Apple Design" agent skill, https://github.com/emilkowalski/skills/tree/main/skills/apple-design. MIT License — see LICENSE in this folder.
