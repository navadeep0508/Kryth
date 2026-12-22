---
name: run-tests
description: How to run the full KRYTH test suite and interpret results.
---

# Running KRYTH Tests

## Python Tests (Must Always Pass)

```powershell
# Run from the repository root
rtk python -m pytest -q --tb=short
```

**Historical baseline:** `496 passed, 1 skipped`  
**Latest observed:** `497 passed, 1 skipped` on 2026-11-26; use `docs/DEVELOPMENT_STATUS.md` for the newest result.

If a regression fails, investigate and fix it before accepting the milestone. Continue only with independent work while a dependency/environment blocker is diagnosed; record the blocked gate honestly.

## TypeScript Tests (OpenTUI)

```powershell
# Run with tui/ as the working directory
rtk bun test
```

**Latest observed:** `17 passed, 0 failed, 74 assertions` on 2026-11-26.

## TypeScript Type Check

```powershell
# Run with tui/ as the working directory
rtk npx tsc --noEmit
```

**Expected:** No errors.

## Rust Tests (once apps/desktop exists)

```powershell
# Run with apps/desktop/src-tauri/ as the working directory
rtk cargo test
```

## Desktop frontend

```powershell
# Run with apps/desktop/ as the working directory
rtk npm run type-check
rtk npm test
rtk npm run build
```

As of 2026-11-26, type-check passes. Vitest is blocked by missing `esbuild`; build's TypeScript phase passes but Vite bundling is blocked by a missing Windows Rolldown binding. These are environment blockers, not passes.

## Interpreting Results

| Output | Meaning |
|---|---|
| `N passed` | Report exact count; Python count must be >= 496 |
| `N failed` | Regression gate failed; fix it before accepting the milestone |
| `N skipped` | Expected — 1 platform-conditional test |
| `PytestUnraisableExceptionWarning` | Known asyncio pipe warning — ignore |

## CI Gate

Before any milestone is marked complete:
1. Run full Python suite — 496+ passed required
2. Run bun test — current suite count in status tracker, zero failures required
3. Run tsc --noEmit — 0 errors required
4. Run cargo test — 0 failures required (once Rust exists)
