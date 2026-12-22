---
name: python-engineering
description: Modern Python for the KRYTH agent runtime - typing, asyncio, pytest, packaging, performance.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: python bug; pytest fail; failing python test; traceback; pytest; asyncio error; import error; python exception
  stack: python
  phase: implement
---

# Python Engineering (KRYTH runtime)

KRYTH's Python side is the agent intelligence and the tool approval authority.
Preserve its public behavior; extend at stable seams.

## Style and typing

- `from __future__ import annotations` in new modules; annotate every public
  function and every dataclass field.
- Use `dataclass(frozen=True)` or Pydantic for boundary data; plain dicts are
  internal only and never cross a module boundary untyped.
- Prefer `pathlib.Path` over string path math; `X | None` over `Optional[X]`.
- Exceptions: raise specific types with the failing value in the message. Never
  `except Exception: pass` — either handle, log with context, or re-raise.
- No mutable default arguments; use `field(default_factory=...)`.

## Asyncio

- Everything on the hot path is async: tools, bridge handlers, MCP clients.
- Never block the loop: no `time.sleep`, no synchronous `requests`, no
  `subprocess.run` in async code. Use `asyncio.to_thread` or the async client.
- Bound every await that can hang: `asyncio.wait_for(...)` with an explicit
  timeout, and cancel cleanly on `CancelledError` (re-raise after cleanup).
- Create tasks only with a strong reference; `asyncio.create_task` results must
  be awaited or stored, or they are garbage collected mid-flight.
- Prefer `asyncio.TaskGroup`/`gather(..., return_exceptions=False)` over manual
  bookkeeping when fanning out.

## Testing

- `pytest` + `pytest-asyncio`. Tests target behavior at the public seam, not
  private helpers, unless the helper is the security boundary.
- Use `tmp_path` for filesystem work and monkeypatch the config/data dirs so a
  test never touches the user's real `%LOCALAPPDATA%`.
- Parametrize matrices (policy × mode × command) instead of copying tests.
- A test that passes for the wrong reason is worse than none: assert the failure
  mode, not only the success path.

```
rtk py -3 -m pytest -q --tb=short
rtk py -3 -m ruff check .
```

## Packaging

- Dependencies live in `pyproject.toml` with bounded ranges; test-only tools go
  in the `test` extra, quality tools in `lint`.
- Ship package data explicitly (skills, prompts, assets) or the packaged app will
  silently lose them.
- Keep the sidecar importable as `python -m kryth.bridge`; if you move modules,
  update every entry point and re-run the bridge `--describe` check.

## Performance

Measure before optimizing (`py-spy`, `time.perf_counter` around the real call).
Usual wins: avoid re-parsing/re-reading per call, cache pure lookups, batch
filesystem work, and keep hot regexes precompiled at module level.

## Definition of done

- New behavior is covered by a test that failed before the change.
- No unhandled exception path added to a bridge command.
- `pytest`, `ruff` exit 0; report the counts.
