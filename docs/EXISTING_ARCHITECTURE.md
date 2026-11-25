# KRYTH Existing Architecture

**Status:** Production Python agent engine (do not rewrite)

---

## 1. Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                    KRYTH Agent Engine                    │
│                                                          │
│  ┌──────────┐    ┌─────────────┐    ┌────────────────┐  │
│  │  Config  │───▶│   Session   │───▶│  LLMClient     │  │
│  └──────────┘    └──────┬──────┘    └────────────────┘  │
│                         │                                │
│           ┌─────────────┼──────────────┐                 │
│           ▼             ▼              ▼                  │
│  ┌─────────────┐ ┌──────────────┐ ┌──────────────────┐  │
│  │ToolRegistry │ │ApprovalMgr   │ │ContextManager    │  │
│  └─────────────┘ └──────────────┘ └──────────────────┘  │
│                                                          │
│  ┌────────────────────────────────────────────────────┐  │
│  │                    Agent (run loop)                 │  │
│  │  submit_prompt → stream_completion → tool_dispatch  │  │
│  │       └── yield AgentEvent (async generator)        │  │
│  └────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
              │                           │
       ┌──────▼──────┐           ┌────────▼────────┐
       │ Legacy TUI  │           │  Bridge Server  │
       │ (Rich/PTK)  │           │ (HTTP + WS)     │
       └─────────────┘           └────────┬────────┘
                                          │
                          ┌───────────────┼──────────────┐
                          ▼               ▼              ▼
                     ┌─────────┐   ┌──────────┐   ┌──────────┐
                     │ OpenTUI │   │ Tauri 2  │   │ stdio    │
                     │   CLI   │   │ Desktop  │   │ (future) │
                     └─────────┘   └──────────┘   └──────────┘
```

---

## 2. Agent Loop (`agent/agent.py`)

The `Agent` class is an async context manager that wraps a single `Session`.

### Entry Points

```python
async with Agent(config, confirmation_callback, resume) as agent:
    async for event in agent.run(message):
        # AgentEvent stream
```

### Event Types (from `agent/events.py`)

| Event | Description |
|---|---|
| `agent_start` | Loop begins, initial message |
| `agent_end` | Loop complete — includes usage, status, interruption |
| `agent_error` | Fatal error in agent loop |
| `text_delta` | Streaming text chunk from LLM |
| `text_complete` | Full assembled LLM response |
| `reasoning_delta` | Streaming thinking chunk |
| `reasoning_complete` | Full reasoning response |
| `tool_call_start` | Tool invocation begins |
| `tool_call_complete` | Tool result available |
| `usage` | Token usage per completion |
| `context_budget` | Context window utilization |
| `compaction_done` | Transcript was summarized |

---

## 3. Session (`agent/session.py`)

The `Session` wires all stateful components:

| Component | Class | Purpose |
|---|---|---|
| LLM client | `LLMClient` | Provider-agnostic streaming |
| Tool registry | `ToolRegistry` | All registered tools |
| Approval manager | `ApprovalManager` | Policy enforcement |
| Context manager | `ContextManager` | Message window budget |
| Chat compactor | `ChatCompactor` | Token reduction via summarization |
| Development supervisor | `DevelopmentSupervisor` | Task state machine |
| Loop detector | `LoopDetector` | Infinite loop prevention |
| Hook system | `HookSystem` | Lifecycle callbacks |
| Session store | `SessionStore` | SQLite persistence |
| Browser manager | `BrowserManager` | Browser automation |
| MCP manager | `MCPManager` | External tool servers |

---

## 4. Configuration (`config/config.py`)

```python
class Config(BaseModel):
    cwd: Path                    # Working directory
    model: ModelConfig           # name, temperature, context_window
    reasoning: ReasoningConfig   # enabled, effort, max_tokens
    session: SessionConfig       # enabled, max_checkpoints
    approval: ApprovalPolicy     # YOLO | ON_REQUEST | AUTO_EDIT | ...
    execution_mode: ExecutionMode # NORMAL | HEADLESS
    browser: BrowserConfig        # Browser automation settings
    mcp: dict[str, MCPServerConfig]
    ...
```

**ApprovalPolicy** (`config/config.py`):
- `YOLO` — auto-approve all tools
- `AUTO_EDIT` — auto-approve edits, ask for bash
- `ON_REQUEST` — explicit confirmation for mutating tools
- `SUGGEST` — suggest only, never execute

---

## 5. Tool System (`tools/`)

### Base Classes (`tools/base.py`)

```python
class ToolBase:
    name: str
    description: str
    async def execute(params: dict) -> ToolResult

class ToolResult:
    success: bool
    output: str
    error: str | None
    diff: FileDiff | None
    exit_code: int | None
    execution_status: ExecutionStatus
    metadata: dict
    truncated: bool
```

### Registered Tools

| Tool Name | Purpose |
|---|---|
| `edit` | Patch file contents |
| `write` | Write/create files |
| `read` | Read file contents |
| `bash` | Execute shell commands |
| `glob` | File pattern matching |
| `search` | Code search (ripgrep/grep) |
| `memory` | Persistent agent memory |
| `browser_setup` | Initialize browser session |
| `browser_execute_plan` | Multi-step browser automation |
| MCP tools | External MCP server tools |

---

## 6. Bridge Server (`kryth/bridge/`)

### Protocol (`kryth/bridge/protocol.py`)

- **Protocol version:** `1.0`
- **Desktop service protocol:** `1`
- **Supported versions:** `frozenset({"1.0"})`

### Transports

| Transport | Description |
|---|---|
| `--ws` | Localhost authenticated WebSocket + HTTP |
| `--stdio` | NDJSON over stdin/stdout |
| `--describe` | Emit metadata JSON and exit (no agent) |

### Security

- `x-kryth-service-token` header or `?token=` query param (HMAC-safe comparison)
- `is_allowed_local_origin()` — allows `tauri://`, `app://`, `file://`, loopback
- Discovery file: `%LOCALAPPDATA%/kryth/kryth/desktop/bridge.discovery.json`
- Lock file: `%LOCALAPPDATA%/kryth/kryth/desktop/bridge.lock`
- `service_epoch` UUID per process restart

### RPC Commands

| Command | Description |
|---|---|
| `submit_prompt` | Start agent run |
| `get_state` | Get current agent state |
| `get_session_history` | Paginated session list |
| `approval_response` | Respond to approval request |
| `set_mode` | Change execution mode |
| `interrupt` | Cancel current run |

---

## 7. OpenTUI Frontend (`tui/`)

- **Runtime:** Bun 1.3.13
- **Framework:** TypeScript + React + OpenTUI
- **Tests:** 4 passed (bun test)
- **TypeScript:** Clean (tsc --noEmit)
- **Launch:** `python -m kryth.bridge --ws` → bridge discovers port → `bun run tui/`
