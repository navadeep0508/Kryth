# KRYTH Desktop Migration Plan

> This plan's former phase list is historical and no longer matches the current 18-milestone tracker. Use [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) and the master directive's M0–M17 ordering as the live status. The architecture constraints below remain applicable.

**Objective:** Build KRYTH Desktop (Tauri 2) around the existing Python agent engine.

---

## Frozen Architecture

| Layer | Technology | Rationale |
|---|---|---|
| Desktop shell | Tauri 2 | Lightweight, Rust-native, no Electron bloat |
| Native backend | Rust | Process management, security, ConPTY |
| Frontend | React + TypeScript + Tailwind + shadcn | Industry standard; composable |
| Editor | Monaco Editor | VS Code engine; language support |
| Terminal | xterm.js + Rust ConPTY | Real PTY on Windows |
| Agent | Python sidecar | Existing KRYTH runtime — zero rewrite |
| Communication | Authenticated localhost WebSocket | Existing bridge protocol |
| State | Zustand + TanStack Query | Lightweight, reactive |
| Validation | Zod (TS) + Pydantic (Python) | Already present |
| DB | SQLite via tauri-plugin-sql | Sessions, settings |
| Secrets | Windows Credential Manager | keyring Python-side |
| Tests | Vitest, pytest, cargo test, Playwright | Full-stack coverage |

---

## Phase Milestones

### M0: Repository Audit Gate ← CURRENT
- [x] Audit all source files
- [x] Record baseline (496 passed)
- [x] Create feature/desktop branch
- [x] Create docs/
- [x] Create .agents/

### M1: Commit Existing Work
- [ ] Commit all 15 modified files + untracked bridge/tui/browser
- [ ] Tag: `v0.0.45-desktop-baseline`

### M2: Engineering Skills
- [x] Create .agents/rules/ (8 policy files)
- [x] Create .agents/skills/ (key SKILL.md files)
- [x] Create root AGENTS.md

### M3: Tauri Project Init
- [ ] Initialize `apps/desktop/` with `cargo tauri init`
- [ ] Configure `src-tauri/tauri.conf.json`
- [ ] Set up React + TypeScript + Vite + Tailwind + shadcn
- [ ] Configure Tauri capabilities (file, shell, window)
- [ ] Set KRYTH icon (metallic-K)
- [ ] Verify `cargo tauri dev` launches blank window

### M4: Python Sidecar Lifecycle
- [ ] Configure `kryth-bridge` as a Tauri sidecar binary
- [ ] Rust: `SidecarManager` — start, health poll, shutdown
- [ ] Discovery file reader in Rust
- [ ] Stale process recovery
- [ ] Single-instance enforcement via lock file
- [ ] `cargo test` for sidecar manager

### M5: WebSocket Bridge Adapter
- [ ] TypeScript `KrythBridgeClient` — connect, auth, event stream
- [ ] React hook `useKrythSession`
- [ ] Zod schemas for all protocol events
- [ ] `service_epoch` reconnect rehydration
- [ ] Vitest coverage

### M6: Conversation UI
- [ ] Chat panel with text_delta streaming
- [ ] Tool activity indicators (tool_call_start/complete)
- [ ] Tool output expansion
- [ ] Reasoning display (collapsible)
- [ ] Usage/token meter

### M7: Monaco Editor
- [ ] Editor panel with file open/close
- [ ] File tree sidebar
- [ ] Syntax highlighting (via Monaco language workers)
- [ ] Read-only mode until project loaded

### M8: Diff Viewer
- [ ] Monaco diff editor for file changes
- [ ] FileDiffAttachment rendering
- [ ] Accepts/reverts per file

### M9: Terminal (xterm.js + ConPTY)
- [ ] xterm.js panel
- [ ] Rust ConPTY backend via Tauri command
- [ ] Resize handling
- [ ] TerminalOutputAttachment rendering from bridge

### M10: Approval System
- [ ] ApprovalRequest event → modal dialog
- [ ] Tool context display (command, risk level)
- [ ] Approve / Reject with timeout
- [ ] Sends `approval_response` RPC

### M11: Session Management
- [ ] Session list from `get_session_history`
- [ ] Resume session
- [ ] New session
- [ ] Session title display

### M12: Plan Display
- [ ] `plan_updated` event → plan panel
- [ ] Step status indicators
- [ ] Collapsible steps

### M13: Settings UI
- [ ] Model selector (from --describe metadata)
- [ ] ApprovalPolicy picker
- [ ] Provider credential management (Windows Credential Manager via keyring)
- [ ] Working directory selection

### M14: Error Handling and Recovery
- [ ] Backend crash detection
- [ ] Auto-restart with reconnect
- [ ] User notification
- [ ] Session state recovery via state_snapshot

### M15: Windows Packaging
- [ ] NSIS installer
- [ ] WiX MSI
- [ ] Code signing (self-signed for dev; placeholder for prod)
- [ ] Auto-update via tauri-plugin-updater

### M16: Security Audit
- [ ] Capability review (Tauri allowlist)
- [ ] Token never in frontend state logs
- [ ] No shell execution outside bridge
- [ ] Origin restriction verified
- [ ] Input validation (Zod + Pydantic)

### M17: Integration Testing
- [ ] Full E2E: launch → open project → chat → tool → approve → diff → close
- [ ] Playwright tests for desktop UI
- [ ] Crash recovery test
- [ ] All 496 Python tests still pass

---

## Constraints

1. **Never rewrite the Python agent engine.**
2. **Never bypass ApprovalManager — enforcement is backend-only.**
3. **CLI `kryth` and PyPI package must remain intact.**
4. **OpenTUI `tui/` must remain functional independently.**
5. **No feature is "done" without a passing test.**
6. **No credential in frontend state, URL, or logs.**
7. **All Tauri capabilities must be explicitly allowlisted — deny by default.**
