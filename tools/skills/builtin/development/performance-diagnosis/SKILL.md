---
name: performance-diagnosis
description: Measure, attribute and fix performance problems in startup, rendering, queries and command latency.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: react; typescript; component; re-render; rerender; frontend; zustand; vitest
  phase: implement
---

# Performance Diagnosis

No optimization without a measurement, no speedup claim without a before/after.

## 1. Define the metric

Pick one user-visible measurement and its budget:

- startup to interactive (ms), first terminal byte (ms), turn latency (ms),
  render commit (ms), query time (ms), memory (MB), idle CPU (%).
- Name the environment (machine, build: dev vs release, cold vs warm).

## 2. Measure

- **Python**: `time.perf_counter` around the real call, `cProfile`/`py-spy` for
  hot paths, `tracemalloc` for allocations.
- **Rust**: `cargo build --release` before timing; `cargo flamegraph` or
  `std::time::Instant` counters around supervision steps.
- **React**: DevTools Profiler for commit times, `performance.mark` for
  interaction latency; React StrictMode off for production-like numbers.
- **SQLite**: `EXPLAIN QUERY PLAN`, `ANALYZE`, and row counts.
- **Process spawn**: time the command, not the warm cache — repeat 5× and take
  the median, because one-off numbers are noise.

## 3. Attribute

Split the total into stages (parse → dispatch → execute → serialize → render).
Optimize the largest stage, not the most interesting one. Look for:

- N+1 patterns: per-item IO, per-event re-render, per-call re-parse.
- Repeated work that could be cached (regex compilation, schema parsing, path
  resolution, derived state).
- Serialization of large payloads through the bridge; payload size is often the cost.
- Synchronous work on a hot loop, and locks held across awaits.

## 4. Fix minimally

Prefer one targeted change: cache the pure computation, batch the IO, add the
index, virtualize the list, debounce the stream. Do not restructure a subsystem
for a 5% win.

## 5. Prove it

Re-run the same measurement on the same environment and report:

```
before: 412 ms (median of 5)
after:  268 ms (median of 5)
command: rtk py -3 bench/turn_latency.py
```

Add a regression guard when the metric matters: a test with a generous threshold
(fails when the behavior regresses by an order of magnitude, not by 5 ms).

## Anti-patterns

- Optimizing by intuition, then asserting an improvement.
- Comparing dev-build numbers with release-build claims.
- Micro-benchmarking a function that is not in the measured hot path.
- Trading correctness or cancellation safety for latency.
