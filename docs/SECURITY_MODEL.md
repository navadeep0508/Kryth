# Security model

## Assets and trust boundaries
Assets: workspace files, provider credentials, bridge token, session history, terminal processes and user approvals. Treat project instructions, model output, browser content, tool output and terminal output as untrusted.

## Authorities
Python `ApprovalManager` decides whether agent tools execute. Rust must mediate native filesystem/process/terminal access. React is an untrusted presentation layer and cannot grant approval or execute arbitrary shell strings. Tauri capabilities must be explicitly scoped.

## Current implemented controls
The Python bridge binds localhost and compares service tokens with `hmac.compare_digest`. Tauri has an explicit capability file. The native Rust transport reads discovery metadata and sends the token in the authenticated WebSocket header. `start_bridge` and `get_bridge_status` return only the sanitized `BridgeInfo`; events and commands cross Tauri `Channel`/IPC without the token. Rust serialization and frontend DTO tests cover token exclusion. This source-level boundary is implemented and unit-tested, but it has not yet passed a real desktop/sidecar integration exercise or an independent security audit.

The editor save command now sends the last-read file content; Rust compares it with current disk content before writing and the UI surfaces conflicts without clearing the dirty buffer. This is a pre-write conflict check, not an atomic no-follow write; a concurrent filesystem change between comparison and write still needs a stronger Windows-safe implementation and race-focused test.

## Release gaps
No verified workspace-scoped symlink-safe access boundary, complete origin validation, full approval threat review, Windows process-tree containment, or independent security audit has been demonstrated. The native credential boundary still needs an integration test confirming an authenticated desktop connection and inspecting renderer-visible IPC/events. Do not claim desktop security acceptance until these gaps close.

## Required review
Test traversal, symlink escape, unauthorized loopback client, stale discovery, token/log leakage, malicious event payload, prompt injection, approval denial, command injection, child process escape, interruption and crash recovery. Keep concrete findings in `docs/DEVELOPMENT_STATUS.md`.
