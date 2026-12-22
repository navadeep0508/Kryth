# KRYTH TUI — M10.3 Failure Root-Cause Analysis

Date: 2026-11-28  
Bun version: `1.4.5` (`%TEMP%\bun-isolated\bun-windows-x64\bun.exe`)

---

## 1. Failure A: `tui/tests/phase4_streaming.test.tsx:269`

- **Observed failure**: `Expected: 4, Received: 1` for `new Set(frames).size` in `"spinner frame progression and elapsed timer formatting"`.
- **Root cause**: `tui/src/theme/monochrome.ts` sets `REDUCED_MOTION = true` when `process.env.TERM === "dumb"` (or `KRYTH_REDUCED_MOTION=1` / `REDUCED_MOTION=1`). In `tui/src/state/animation.ts`, `getSpinnerGlyph(frame, active)` returned static `GLYPHS.running` whenever `REDUCED_MOTION` was true at module load time, so headless/dumb-terminal test runs collapsed all 4 frames into 1.
- **Fix**: Added an optional `reducedMotion = REDUCED_MOTION` parameter to `getSpinnerGlyph` in `tui/src/state/animation.ts` (preserving production `REDUCED_MOTION` behavior), and updated `tui/tests/phase4_streaming.test.tsx` to assert both animated progression (`reducedMotion = false` -> 4 distinct frames) and static reduced-motion fallback (`reducedMotion = true`).

---

## 2. Failure B: `tui/tests/tui.test.tsx:698`

- **Observed failure**: `Expected: "Running bash...", Received: "Running ls"` in `"approval_request syncs tool status to awaiting_approval and approval_resolved restores it"`.
- **Root cause**: `formatToolActivity` in `tui/src/state/reducer.ts` intentionally formats `bash` tool calls using the first line of `arguments.command` (`"Running ls"` when `arguments: { command: "ls" }`), whereas `tui/tests/tui.test.tsx:698` still asserted the older `"Running bash..."` label.
- **Fix**: Updated `tui/tests/tui.test.tsx:698` to assert `"Running ls"`, matching the current `formatToolActivity` behavior.

---

## 3. Verification

- `bun test tests/phase4_streaming.test.tsx`: **5 pass, 0 fail** (`42 expect()`, `184ms`)
- `bun test tests/tui.test.tsx`: **19 pass, 0 fail** (`74 expect()`, `1127ms`)
- `bun test`: **29 pass, 0 fail** (`142 expect()` across 3 files, `1.51s`)
