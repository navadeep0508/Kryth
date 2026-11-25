# KRYTH Reusable Components for Desktop

This document identifies existing Python components that the Tauri 2 desktop frontend MUST reuse — not reimplement.

---

## 1. Must Reuse — Zero Changes

| Component | Location | Reuse Method |
|---|---|---|
| Agent loop | `agent/agent.py` | Sidecar — connect via bridge |
| Session management | `agent/session.py` | Sidecar — managed by KrythService |
| ApprovalManager | `safety/approval.py` | Sidecar — backend enforces policy |
| ContextManager | `context/manager.py` | Sidecar — no frontend awareness needed |
| ToolRegistry | `tools/registry.py` | Sidecar — Rust only dispatches via RPC |
| All tools | `tools/core/`, `tools/browser/`, `tools/mcp/` | Sidecar — backend executes |
| Session store | `agent/store.py` | Sidecar — `get_session_history` RPC |
| Configuration | `config/config.py` | Sidecar — `--describe` returns metadata |
| Hook system | `hooks/hook_system.py` | Sidecar — transparent |
| DevelopmentSupervisor | `utils/development_supervisor.py` | Sidecar — task_checkpoint in events |

---

## 2. Reuse via Bridge Protocol

The bridge protocol (`kryth/bridge/protocol.py`) is the contract between desktop and Python:

### Events (Python → Desktop)

| Event Type | Data | Frontend Use |
|---|---|---|
| `session_ready` | session_id, epoch | Session init complete |
| `text_delta` | content | Stream to conversation panel |
| `text_complete` | content | Final LLM response |
| `reasoning_delta` | content | Optional thinking display |
| `tool_call_start` | call_id, name, arguments | Tool activity indicator |
| `tool_call_complete` | call_id, name, success, output, diff | Tool result panel |
| `approval_request` | call_id, tool_name, params, risk | Approval UI |
| `approval_resolved` | call_id, decision | Dismiss approval UI |
| `plan_updated` | steps | Plan/task panel |
| `agent_error` | error, details | Error display |
| `usage` | usage, turn_usage | Token meter |
| `state_snapshot` | full state | UI reconstruction on reconnect |

### Commands (Desktop → Python)

| Command | Payload | Purpose |
|---|---|---|
| `submit_prompt` | message, session_id? | Start agent run |
| `get_state` | session_id | Poll current state |
| `get_session_history` | page, page_size | Session list |
| `approval_response` | call_id, approved | Approve/reject tool |
| `set_mode` | mode | Change ApprovalPolicy |
| `interrupt` | — | Cancel current run |

---

## 3. Adapt / Wrap

| Component | Location | Adaptation Needed |
|---|---|---|
| OpenTUI frontend | `tui/` | Keep as independent TUI mode — no changes |
| Legacy TUI | `ui/` | Keep as legacy fallback — no changes |
| CLI entry | `main.py` | Keep all commands — add `--gui-launch` path |
| Bridge server | `kryth/bridge/server.py` | Already complete — no changes needed |

---

## 4. Desktop-Only New Components

| Component | Layer | Technology |
|---|---|---|
| Tauri app shell | Native | Rust + Tauri 2 |
| Python sidecar manager | Rust | `tauri-plugin-shell` |
| WebSocket bridge adapter | TypeScript | Custom hook |
| Monaco editor | React | `@monaco-editor/react` |
| xterm.js terminal | React | `xterm` + `xterm-addon-fit` |
| File tree | React | `@headlessui/react` + custom |
| Diff viewer | React | Monaco diff editor |
| Approval dialog | React | Radix Dialog + custom |
| Session manager | React | Zustand + TanStack Query |
| Tauri capabilities | Config | `src-tauri/capabilities/` |
