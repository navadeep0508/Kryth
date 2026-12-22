# Rule: DESKTOP_ONLY_ARCHITECTURE

**Priority:** HIGH

## Rule

KRYTH is a desktop-only product. The supported runtime is the Rust/Tauri shell
plus the headless Python WebSocket sidecar. There is no CLI or TUI to maintain.

You MUST:
- Keep `python -m kryth.bridge --describe` working for desktop launch metadata.
- Keep `python -m kryth.bridge` (headless WebSocket bridge) working.
- Keep the packaged `kryth` distribution installable and importable.
- Preserve the bridge protocol contract used by the Tauri shell and renderer.

You MUST NOT:
- Reintroduce a terminal REPL, OpenTUI client, or `main.py` CLI surface.
- Add Click, prompt-toolkit, or Rich back as runtime dependencies.
- Break the sidecar startup contract: ephemeral `127.0.0.1:0` binding, the
  structured `{"port": <port>}` stdout ready line, and token auth via
  `KRYTH_BRIDGE_TOKEN` / the first WebSocket message.

## Verification

```powershell
python -m kryth.bridge --describe
python -m kryth.bridge --help
python -m pytest -q --tb=short
```
