# Contributing to KRYTH

Thank you for contributing to KRYTH.

## Architecture Overview
KRYTH is a Windows desktop AI agent built with:
- **Desktop Shell:** Tauri 2 + Rust (`apps/desktop/src-tauri/`)
- **Frontend UI:** React 19 + TypeScript + Tailwind CSS (`apps/desktop/src/`)
- **Agent Runtime & Bridge:** Python 3.11+ (`kryth/bridge/`, `agent/`, `tools/`, `safety/`)

## Getting Started
See [Development Setup, Testing & Packaging](docs/development/setup-and-building.md) for prerequisites, environment setup, and build commands.

## Pull Request Checklist
1. Branch from `main` or the active feature branch with focused, single-purpose changes.
2. Preserve existing docstrings, comments, and security boundaries (`tools/registry.py`, `safety/approval.py`).
3. Run all relevant verification checks before opening a PR:
   - `npm run type-check` and `npm test` in `apps/desktop/`
   - `cargo test --lib` in `apps/desktop/src-tauri/`
   - Relevant `pytest` suites (including `tests/agent-reliability/security/test_workspace_security.py` for any path/tool changes)
4. Never commit `.env` files, API keys, service tokens, or personal local paths.
