---
name: bridge-protocol
description: KRYTH bridge protocol event and command reference for desktop development.
---

# KRYTH Bridge Protocol Reference

The bridge is the communication layer between the KRYTH Python engine and desktop/TUI frontends.

## Transport Options

```bash
# Localhost WebSocket + HTTP (for desktop)
python -m kryth.bridge --ws --gui-launch --cwd <dir> --data-root <dir>

# Stdio NDJSON (for TUI)
python -m kryth.bridge --stdio --cwd <dir>

# Metadata only — fast, no agent start
python -m kryth.bridge --describe --cwd <dir> --data-root <dir>
```

## Authentication

All requests require the service token from the discovery file.

```
Header: x-kryth-service-token: <token>
   OR
Query:  ?token=<token>
```

Discovery file location (Windows):
```
%LOCALAPPDATA%\kryth\kryth\desktop\bridge.discovery.json
```

Discovery file schema:
```json
{
  "port": 54321,
  "token": "<32-byte-urlsafe>",
  "pid": 12345,
  "service_epoch": "<uuid>",
  "started_at": "2026-11-26T...",
  "protocol": "1.0"
}
```

## HTTP Endpoints

### GET /health
Returns instance identity. Requires token.

```json
{
  "status": "ok",
  "pid": 12345,
  "started_at": "2026-11-26T...",
  "protocol": "1.0",
  "service_epoch": "<uuid>"
}
```

### POST /rpc
Send a command. Requires token. Body: `CommandRequest`.

```json
{
  "type": "submit_prompt",
  "id": "req-001",
  "payload": { "message": "Hello" }
}
```

## WebSocket Endpoint

```
ws://127.0.0.1:<port>/ws?token=<token>
```

Events are sent as JSON text frames. Each event is a `BridgeEvent`:

```json
{
  "protocol": "1.0",
  "type": "text_delta",
  "seq": 42,
  "timestamp": "2026-11-26T...",
  "data": { "content": "Hello" },
  "request_id": "req-001"
}
```

## Event Reference

### Session Events
- `session_ready` — `{ session_id, service_epoch, protocol }`
- `state_snapshot` — Full state for reconnect rehydration

### Text Streaming
- `text_delta` — `{ content }` — partial LLM output
- `text_complete` — `{ content }` — full assembled response
- `reasoning_delta` — `{ content }` — thinking chunk (some models)
- `reasoning_complete` — `{ content }` — full thinking

### Tool Events
- `tool_call_start` — `{ call_id, name, arguments }`
- `tool_call_complete` — `{ call_id, name, success, output, diff, exit_code, metadata }`

### Approval Events
- `approval_request` — `{ call_id, tool_name, params, is_dangerous, affected_paths }`
- `approval_resolved` — `{ call_id, decision }`

### Agent Events
- `agent_start` — `{ message }`
- `agent_end` — `{ response, usage, execution_status, task_checkpoint }`
- `agent_error` — `{ error, details }`

### Usage Events
- `usage` — `{ usage: { input_tokens, output_tokens, total_tokens }, turn_usage }`
- `context_budget` — `{ context_budget: { used, limit, utilization } }`

## Command Reference

### submit_prompt
```json
{ "type": "submit_prompt", "payload": { "message": "...", "session_id": "..." } }
```

### get_session_history
```json
{ "type": "get_session_history", "payload": { "page": 0, "page_size": 20 } }
```

### approval_response
```json
{ "type": "approval_response", "payload": { "call_id": "...", "approved": true } }
```

### interrupt
```json
{ "type": "interrupt", "payload": {} }
```

### set_mode
```json
{ "type": "set_mode", "payload": { "mode": "YOLO" } }
```

## Protocol Version

Current: `"1.0"` — defined in `kryth/bridge/protocol.py`.
