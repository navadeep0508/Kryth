# ADR 0003: Authenticated loopback bridge

Status: accepted for the existing adapter; production hardening still required.

## Context
The Python runtime and Tauri UI are separate processes with distinct responsibilities.

## Decision
Use the existing authenticated localhost HTTP/WebSocket bridge for agent requests/events. Discovery metadata communicates port, token, PID and service epoch under the configured data root.

## Consequences
Loopback is not treated as trusted by itself. Validate token, process identity, epoch, origin and event schemas. The current token reaches renderer memory and the WS protocol permits query-token authentication; both are tracked hardening gaps. A future Rust-held proxy design requires a protocol ADR and cross-language tests.
