# Event protocol

## Implemented contract (Python bridge v1.0)
`kryth/bridge/protocol.py` defines bridge requests/events. Current event JSON uses `protocol`, `type`, `seq`, `timestamp`, `data`, and optional `request_id`; the service emits `session_ready`, `state_snapshot`, text, tool, question, agent and usage events. Commands include `submit_prompt`, `get_session_history`, `submit_user_input`, `interrupt`, and `set_mode`. See `.agents/skills/bridge-protocol/SKILL.md` for the current field reference.

## Authentication and transport
The Python server binds loopback and validates the service token using constant-time comparison. The token is stored in discovery metadata read by Rust. The desktop Rust transport sends it only in `x-kryth-service-token`; it does not place the token in a URL or return it to React. React sends typed command DTOs through Tauri IPC and receives event DTOs through a `Channel`. The browser-only development fallback still supports query-token WebSockets and is not the production desktop transport.

## Target desktop contract
Validate schemas on both sides; bind each event to protocol version, session/task identity and service epoch; detect duplicates/order gaps; negotiate capabilities; handle heartbeats, cancellation, reconnect and snapshot replay. The master directive's `KrythEvent` envelope is a target, not the current wire shape.

## Compatibility policy
Do not silently rename v1.0 fields. Introduce negotiated versions and fixtures before incompatible change. Cross-language tests must use the same fixture bytes and reject malformed/unknown critical fields safely.

## Status
Current Python protocol tests exist. Desktop contract compatibility has a pytest test. Rust/TypeScript test execution and real reconnect/replay demonstration remain incomplete; see status tracker.
