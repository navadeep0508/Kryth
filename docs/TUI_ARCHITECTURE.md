# KRYTH OpenTUI Architecture & Migration Guide

## Overview

KRYTH's terminal interface has been upgraded from the Rich + `prompt_toolkit` REPL to a modern, monochrome OpenTUI + React frontend (`tui/`), communicating with the unchanged KRYTH Python engine through a structured JSON application service (`kryth/bridge/`).

```
+----------------------------+       NDJSON (stdio)       +---------------------------+
|   KRYTH OpenTUI Frontend   | <========================> |     KrythService          |
|   (tui/, TypeScript/React) |                            |     (kryth/bridge/)       |
+----------------------------+                            |                           |
                                                          |  Wraps existing Python:   |
+----------------------------+    WebSocket (127.0.0.1)   |  - Agent & Session        |
|   Vulcan Code Desktop      | <========================> |  - AgentEvent stream      |
|   (planned desktop client) |                            |  - ToolRegistry           |
+----------------------------+                            |  - ApprovalManager        |
                                                          |  - ContextManager/Memory  |
                                                          |  - SessionStore/Checkpoint|
                                                          +---------------------------+
```

## Non-Negotiable Architecture Guarantees

- **Zero agent-engine rewrite:** `Agent`, `Session`, `AgentEvent`, `ToolRegistry`, `ApprovalManager`, `ContextManager`, `ChatCompactor`, `SessionStore`, `DevelopmentSupervisor`, and `Config` remain the single source of truth in Python.
- **No terminal scraping:** The frontend communicates exclusively via structured versioned JSON messages (`protocol: "1.0"`).
- **Approval enforcement:** All tool confirmations are evaluated by `ApprovalManager.check_approval(...)`. When confirmation is required, `KrythService` emits `approval_request` and suspends the tool coroutine until an explicit `approval_response` (`allow_once`, `allow_session`, `reject`, `cancel`) arrives. Cancellations and disconnects fail closed.
- **Session format compatibility:** Sessions and checkpoints continue to be persisted in `SessionStore` with zero format changes.

## Directory Layout

- `kryth/bridge/protocol.py` — Versioned JSON `CommandRequest` and `BridgeEvent` schema (`PROTOCOL_VERSION = "1.0"`).
- `kryth/bridge/service.py` — Transport-agnostic `KrythService` orchestrating `Agent`, `ApprovalManager`, `SessionStore`, `ChatCompactor`, `SetupWizard`, and `Config`.
- `kryth/bridge/server.py` — `StdioBridgeServer` (NDJSON for OpenTUI) and `WebSocketBridgeServer` (RFC 6455 localhost server for Vulcan Code desktop).
- `kryth/bridge/__main__.py` — CLI entry point (`python -m kryth.bridge --stdio` or `--ws`).
- `kryth/tui_launcher.py` — Launches the OpenTUI React app via Bun with Windows-safe `SIGINT` handling and automatic fallback detection.
- `tui/src/` — OpenTUI React application:
  - `protocol/types.ts` — TypeScript event/command contracts.
  - `bridge/client.ts` — Stdio/WebSocket bridge client.
  - `theme/monochrome.ts` — Black/white/grayscale design tokens and `SyntaxStyle`.
  - `state/reducer.ts` — Pure state reducer for feed, plans, approvals, modals, and usage.
  - `components/` — `Header`, `ConversationView`, `PromptInput`, `PlanPanel`, `DiffView`, `ApprovalPrompt`, `ContextMeter`, `StatusBar`, `ModalOverlay`, and `tools/*` dedicated tool renderers (`ReadToolView`, `WriteToolView`, `EditToolView`, `PatchToolView`, `TerminalToolView`, `BrowserToolView`, `SearchToolView`, `PlanToolView`, `ResearchToolView`).

## Keyboard Shortcuts

- `Enter`: Submit prompt or execute selected slash command
- `Shift+Enter` / `Ctrl+J`: Insert newline in prompt composer
- `Shift+Tab`: Cycle execution mode (`AUTO` -> `MANUAL` -> `PLAN` -> `ACCEPT EDITS`)
- `Ctrl+O`: Toggle expanded tool execution details & diffs (and approval details when approval is open)
- `Ctrl+P`: Open slash command picker
- `Escape`: Interrupt running turn or close modal/cancel approval
- `Ctrl+C`: Interrupt running turn (press twice within 1.2s or press while idle to exit cleanly)
- `Up`/`Down` + `Enter` (or `y` / `a` / `n`) during approval: Allow once / Allow for session / Reject

## CLI Usage & Legacy TUI Fallback

- `kryth` — Launches the new OpenTUI frontend (falls back to legacy TUI if Bun or `tui/node_modules` is unavailable).
- `kryth --legacy-tui` (or `KRYTH_LEGACY_TUI=1`) — Explicitly launches the legacy Rich/`prompt_toolkit` TUI.
- `kryth "prompt"` — Single-turn non-interactive run (unchanged).
- `kryth bridge --ws --port 8765` — Starts the localhost WebSocket bridge for desktop clients such as Vulcan Code.
- All existing subcommands (`setup`, `login`, `logout`, `sessions`, `upgrade`, `run`) and flags (`--cwd`, `--resume`, `--continue`, `--setup`) remain intact.
