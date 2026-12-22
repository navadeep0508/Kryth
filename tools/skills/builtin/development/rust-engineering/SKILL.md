---
name: rust-engineering
description: Rust for the Tauri shell - ownership, async, errors, clippy, testing, native safety.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: rust; cargo; tauri command; src-tauri; clippy; borrow; sidecar supervision
  stack: rust
  phase: implement
---

# Rust Engineering (Tauri shell)

The Rust side owns native boundaries and process supervision. It does not
duplicate agent reasoning.

## Ownership and borrowing

- Model ownership first: who owns the `Child`, the `Arc<Mutex<_>>`, the buffer?
  Most borrow-checker fights are a data-model problem, not a syntax problem.
- Pass `&str`/`&Path`/`&[T]` in function signatures; return owned types.
- Prefer cloning a small `Arc` over restructuring a whole module to satisfy a
  temporary borrow.
- Keep `MutexGuard` scopes short and never hold one across `.await`.

## Errors

- `Result<T, E>` everywhere fallible; no `unwrap()`/`expect()` outside tests,
  startup assertions, and locks where poisoning is truly unrecoverable.
- Library-style modules: `thiserror` enums with variants that name the action.
  Application edges: `anyhow` with context (`.context("spawn sidecar")`).
- Map errors to user-visible messages at the Tauri command boundary, and log the
  chain, not just the top message. Never leak tokens into logs or events.

## Async

- `tokio` runtime; no blocking calls on the async runtime (`std::thread::sleep`,
  synchronous file IO in hot paths, `Command::output()` on a UI thread).
- Bound everything: `.await` on a timeout for health polls, process waits, and
  IPC; cancel and reap children on shutdown so no orphan process survives.
- Signals and shutdown paths must be idempotent; a second `stop` must not panic.

## Tauri integration

- Commands are thin: parse → call service → map result. Business logic lives in
  testable modules.
- Every capability must be allowlisted in `capabilities/*.json`; never widen a
  permission the task did not need.
- Emit typed events with stable names; keep payload keys stable because the React
  side type-checks against them.

## Tests and quality gates

```
rtk cargo fmt -- --check
rtk cargo clippy --all-targets -- -D warnings
rtk cargo test
```

- Unit-test pure logic; integration-test process supervision with a real short
  child process, and always assert cleanup (no surviving PID).
- `#[allow(...)]` needs a comment explaining why the lint is wrong here.

## Placement rules

1. The safest place for shared logic is Rust only when it is native (window,
   filesystem, lifecycle). Anything agent-related belongs in Python.
2. Prefer `std`/`tokio` over new crates; check `Cargo.toml` before adding one.
3. Avoid `unsafe`. If it is unavoidable, isolate it in a tiny module, document
   the invariant, and add a test that would catch a violation.
