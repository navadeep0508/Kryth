# KRYTH Desktop — Agent Workspace

This repository builds KRYTH Desktop: a production AI coding IDE using Tauri 2 + React + TypeScript as the desktop shell, powered by the existing KRYTH Python agent engine as a sidecar.

## Rules

All agents working in this repository MUST follow the rules in `.agents/rules/`:

1. **[PRESERVE_PYTHON_ENGINE]** — Never rewrite or duplicate the Python agent.
2. **[NO_FAKE_TESTS]** — Never claim PASSED without executing the test.
3. **[APPROVAL_BACKEND_ONLY]** — Never implement approval enforcement in frontend code.
4. **[NO_ORPHAN_PROCESSES]** — Always clean up spawned processes.
5. **[CREDENTIALS_NEVER_LOGGED]** — Never log, expose, or store service tokens in frontend state.
6. **[TAURI_DENY_BY_DEFAULT]** — All Tauri capabilities must be explicitly allowlisted.
7. **[CLI_MUST_REMAIN_INTACT]** — The `kryth` CLI and PyPI package must work throughout development.
8. **[TESTS_NEVER_REGRESS]** — All 496 Python tests must pass at every milestone gate.

## Skills Available

See `.agents/skills/` for specialized skills:

- `audit-python-module` — How to audit a Python module before modifying it.
- `tauri-sidecar` — Initialize and manage the Python sidecar in Tauri 2.
- `bridge-protocol` — KRYTH bridge protocol event and command reference.
- `react-panel` — Build a new React panel for the desktop UI.
- `approval-flow` — Implement approval_request / approval_response flow.
- `monaco-editor` — Integrate Monaco editor in the Tauri frontend.
- `xterm-terminal` — Integrate xterm.js with Rust ConPTY.
- `session-management` — Session list, resume, and state_snapshot handling.
- `diff-viewer` — Display FileDiffAttachment in Monaco diff editor.
- `token-meter` — Render usage events as a context window meter.
- `settings-ui` — Build the settings panel with credential management.
- `windows-packaging` — NSIS/WiX installer with Tauri.
- `security-audit` — Audit Tauri capabilities and bridge security.
- `run-tests` — How to run the full test suite and interpret results.

## Working Directory

```
c:\Users\navadeep\Documents\projects\kryth
```

## Key Commands

```powershell
# Python tests (must always pass)
python -m pytest -q --tb=short

# TypeScript type check
cd tui && npx tsc --noEmit

# TUI tests
cd tui && bun test

# Start bridge server (for development)
python -m kryth.bridge --ws --gui-launch

# Describe bridge metadata
python -m kryth.bridge --describe

# Tauri desktop dev (once M3 complete)
cd apps/desktop && cargo tauri dev
```

## Architecture Decision Records

See `docs/` for all ADRs and architecture documentation.
