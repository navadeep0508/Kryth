---
name: repository-exploration
description: Map an unfamiliar repository - entry points, module graph, tests, contracts - before changing it.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: explore; unfamiliar; how does this work; architecture; map the repo; dependencies
  phase: understand
---

# Repository Exploration

Goal: be able to say, in two minutes, *where this behavior lives, what it depends
on, and what would break if it changed.*

## Sweep order

1. **Orient** — read the top-level `README`, `AGENTS.md`/`CLAUDE.md`, and the
   status doc that the repo declares canonical (KRYTH: `docs/DEVELOPMENT_STATUS.md`).
   These define invariants you must not break.
2. **Inventory** — list manifests (`pyproject.toml`, `package.json`,
   `Cargo.toml`, `tauri.conf.json`) and the top two directory levels. Note which
   directories hold source, which hold tests, which are generated.
3. **Entry points** — find `__main__`, `main.py`, `src-tauri/src/main.rs`,
   `src/main.tsx`, router/command dispatch tables. Entry points reveal the real
   architecture faster than any doc.
4. **Trace one feature end to end** — pick the feature nearest your task and
   follow it from UI action → bridge command → service → tool → result. Note
   every hop and its type.
5. **Tests** — locate the tests for the area and read the assertions, not just
   the file names. They are the executable spec.
6. **Generated code** — identify files marked "generated" and the script that
   produces them. Never hand-edit generated output.

## Commands that answer most questions

```bash
rg -n "class Foo|def foo|export function foo" <dir>   # definitions
rg -n "foo\\(" --type py --type ts                    # call sites
git log --oneline -20 -- <path>                       # recent intent
```

Prefer `code_search`/`glob` over shell loops: one call can carry many patterns,
and matches come back with line numbers so you can read a window instead of a
whole file.

## Deliverable

Write down (in the response, not a new doc unless asked):

- the module that owns the concern, with paths,
- its inbound contract and outbound dependencies,
- the test file that covers it and the exact command to run it,
- unknowns you could not resolve and how you will resolve them.

## Anti-patterns

- Editing before you can name the owning module.
- Treating a stack trace's last frame as the root cause.
- Adding an abstraction because the repo "should" have one; the repo already
  works, and a parallel mechanism is a regression.
