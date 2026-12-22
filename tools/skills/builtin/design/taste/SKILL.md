---
name: taste
description: Anti-slop design taste and visual direction for distinctive, professional interfaces that avoid generic templates.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/Leonxlnx/taste-skill
  author: Leonxlnx
  version: 2.5.1
  repository: https://github.com/Leonxlnx/taste-skill/tree/main/skills/taste-skill
  license-file: LICENSE
  activation-triggers: taste, visual direction, anti-template, premium, polished, distinctive, aesthetic, visual decisions, look and feel
  design-role: visual-decisions
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Design Taste (KRYTH built-in)

Adapted from the official Leonxlnx taste skill at https://github.com/Leonxlnx/taste-skill/tree/main/skills/taste-skill (MIT License). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Visual decisions.** After `frontend-design` sets the art direction, this skill makes the visual calls: palette, composition, copy voice, and "does this look like a template?" judgments. It defers to `impeccable` for cross-interface consistency and polish, and to `emil-design`/`apple-design` for motion. It never introduces a competing design system.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System in `apps/desktop/src/styles/tokens.css` (light default, dark mode, neutral black/white/gray palette, Inter/SF Pro typography, 4px spacing grid, restrained motion). Apply taste *within* this system — do not add random colors, gradients, or glassmorphism. When taste suggests a color outside the existing palette, treat it as a proposal to confirm with the user, not an automatic change.

## House rules (nine, win over everything else)

1. **No caption or description under any image, render, or visual.** Licence credits go in one footer line.
2. **Every visual renders, never an empty ground,** at 1440, 1024, 768, and 390.
3. **One section per screen:** the hero alone on the first screen; every section one or two screens tall at 1440×900; no neighbor's heading peeking in.
4. **Equal left and right content edges.**
5. **Hover micro-animations:** a linked card lifts 2px, a photo zooms 1.02–1.03 inside its frame, buttons step on hover and press on click, underlines draw. The motion layer owns this; never strip or override it. No tilt, carousels, or timed tabs. Every hero enters once on load (`data-enter`); every page carries one dealt moment, two on a long page.
6. **More and better real photographs where they fit;** nicer backgrounds, better heroes, layouts, and fonts.
7. **Real full-colour icons** (a known product's real icon, never a drawn one); small diagram visuals in cards.
8. **Shader effects and scenes only where the trade has a technical subject** (tech, AI, developer tools, gaming, fintech, hardware). KRYTH is a developer tool, so subtle technical moments are acceptable — but never on a generic surface. Keep them restrained to match tokens.css motion.
9. **Addresses:** street and district only; no house number, postcode, or coordinates; no phone in a real format; contacts on `.example`.

## The kind of business decides everything

KRYTH is a **software / developer tool** (site-kind: software). Declare `<html data-type="software">` and `<meta name="page-type" content="software">`. Software leads with its own UI as live HTML showing what it works on — never a generic dashboard or only fragments. Cards show fragments on lit panels with pulsing diagrams and real icons.

## Copy voice (zero AI slop)

Write plain copy in a voice of its own. Avoid AI writing tells: unnecessary ALL-CAPS labels, stacked eyebrow tags, buzzwords like "seamless", "elevate", "unlock", or accented single words in headlines. Use active voice ("Save changes", not "Submit"). Make empty and error states actionable. Every written element does exactly one job.

## Process

1. **Read the brief.** Write down the kind, what is sold, who buys it, the one main action, and the real material (logo, screens, photographs, prices, address, hours).
2. **Arm the finish gate** before any page exists (run the design review against the actual rendered interface).
3. **Write all the copy first** using the copy layer: fact sheet, voice card, page shape, device budget. The h1 names the category and the buyer; one hard fact on the first screen; buttons are a verb and an object.
4. **Plan the page as screens.** One line per section: id, one idea, picture, kind (object/use/parts/world/slot/diagram/type), screens (1 or 2), which section holds a moment and why.
5. **Deal, never choose by taste.** Use deterministic dealing so pages differ; take the first palette and pairing unless it clashes with the client's logo or photographs. Never violet or lavender in KRYTH's own design.
6. **Build.** Each section is `main > section` with one `.wrap`, its h2 first. Build each to its recipe with the system's classes and tokens from tokens.css. Write page CSS only where a reference allows.
7. **Check and look.** Lint copy, check consistency at 1440/1024/820/768/390, shoot and read every screenshot against the checklist. Run the finish gate until `GATE: PASS` or `GATE: OPEN` (max three rounds).
8. **Report:** the gate line, every waiver with its reason, every open FAIL, the kind, the deal, the voice card, assumed facts, and photographs the client must supply.

## Never

- A card, row, or tile that fades in on scroll; a fade-in on every section; parallax on text; scroll-jacking; random blinking.
- Stock photographs passed off as the client's product, people, or place.
- A drawn look-alike of a real logo; invented reviews, quotes, customers, or figures.
- Violet or lavender in KRYTH's own design (a real third-party logo keeps its own colours).
- Copying a reference site's code, copy, pictures, or signature effect.
- Deleting or editing KRYTH's design tokens to clear a check: report the conflict instead.

## Attribution

Source: Leonxlnx, "tasteskill 2.5.1" agent skill, https://github.com/Leonxlnx/taste-skill/tree/main/skills/taste-skill. MIT License — see LICENSE in this folder.
