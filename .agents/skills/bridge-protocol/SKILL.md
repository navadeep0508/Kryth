---
name: bridge-protocol
description: KRYTH bridge protocol event and command reference for desktop development.
---

# KRYTH Bridge Protocol Reference

The bridge is the communication layer between the KRYTH Python engine and desktop/TUI frontends.

## Transport Options

```bash
# Localhost WebSocket + HTTP (for desktop)
rtk python -m kryth.bridge --ws --gui-launch --cwd <dir> --data-root <dir>

# Stdio NDJSON (for TUI)
rtk python -m kryth.bridge --stdio --cwd <dir>

# Metadata only — fast, no agent start
rtk python -m kryth.bridge --describe --cwd <dir> --data-root <dir>
```

## Authentication

All requests require the service token from the discovery file.

```
Header: x-kryth-service-token: <token>
```

WebSocket authentication uses the first WebSocket message to send the token (single-use 60s ticket) instead of `?token=` query parameters. Do not put the token in the URL.

Discovery file location: `<configured --data-root>\bridge.discovery.json`. Tauri passes the same directory to the sidecar and reader; do not append another `kryth\desktop` suffix.

Discovery file schema:
```json
{
  "port": 54321,
  "serviceToken": "<32-byte-urlsafe>",
  "pid": 12345,
  "serviceEpoch": "<uuid>",
  "startedAt": "2026-11-26T...",
  "status": "ready",
  "protocol": "1.0"
}
```

## HTTP Endpoints

Desktop security boundary: Tauri returns only the sanitized `BridgeInfo` DTO to React. Rust reads `bridge.discovery.json`, keeps `serviceToken` in native memory, and authenticates the loopback WebSocket using `x-kryth-service-token`. The React transport uses a Tauri `Channel` for events and typed `bridge_send` IPC for commands. Do not add a command that returns the token or put it in a URL, event, log, or renderer-visible error. Browser-only development fallback may use a local dev token and is not the production desktop path.

### GET /health
Returns instance identity. Requires token.

```json
{
  "status": "starting | ready | failed",
  "host": "127.0.0.1",
  "port": 54321,
  "baseUrl": "http://127.0.0.1:54321",
  "pid": 12345,
  "startedAt": "2026-11-26T...",
  "protocol": "1.0",
  "serviceEpoch": "<uuid>",
  "activeClients": 0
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
ws://127.0.0.1:<port>/ws
```

The token is sent in the first WebSocket message (single-use 60s ticket) rather than as a `?token=` query parameter.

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

### Question Events
- `user_input_required` — `{ request_id, question, options, ... }`
- `user_input_resolved` — `{ request_id, answer, skipped, ... }`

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

### submit_user_input
```json
{ "type": "submit_user_input", "payload": { "request_id": "...", "answer": "..." } }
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
