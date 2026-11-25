---
name: run-tests
description: How to run the full KRYTH test suite and interpret results.
---

# Running KRYTH Tests

## Python Tests (Must Always Pass)

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth
python -m pytest -q --tb=short
```

**Expected baseline:** `496 passed, 1 skipped`

If anything fails, STOP. Fix before continuing.

## TypeScript Tests (OpenTUI)

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth\tui
bun test
```

**Expected:** `4 passed, 0 failed`

## TypeScript Type Check

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth\tui
npx tsc --noEmit
```

**Expected:** No errors.

## Rust Tests (once apps/desktop exists)

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth\apps\desktop\src-tauri
cargo test
```

## Interpreting Results

| Output | Meaning |
|---|---|
| `N passed` | All good — count must be >= 496 |
| `N failed` | STOP — fix before proceeding |
| `N skipped` | Expected — 1 platform-conditional test |
| `PytestUnraisableExceptionWarning` | Known asyncio pipe warning — ignore |

## CI Gate

Before any milestone is marked complete:
1. Run full Python suite — 496+ passed required
2. Run bun test — 4+ passed required
3. Run tsc --noEmit — 0 errors required
4. Run cargo test — 0 failures required (once Rust exists)
