---
name: agent-integration
description: Connect actual agent sessions, plans, tools, approvals and streaming.
---

# agent integration

## Mission
Connect actual agent sessions, plans, tools, approvals and streaming.

## Responsibilities
Map real commands/events to stable session/task DTOs and support cancellation.

## Technical standards
Python executes agent tasks; UI shows only observed runtime events.

## Architecture boundaries
Python executes agent tasks; UI shows only observed runtime events.

## Implementation rules
Implement reconnect snapshot and duplicate handling before progress UI.

## Security considerations
Approval remains Python-authoritative; event payloads cannot self-authorize.

## Required tests
Bridge tests, service tests, frontend event tests, real sidecar request.

## Validation commands
Read bridge-protocol and approval-flow skills plus runtime service.

## Common failure scenarios
Fake success, dropped events or ack misrepresented as task completion.

## Definition of done
Real prompt produces attributable events, cancellation and honest final state.
