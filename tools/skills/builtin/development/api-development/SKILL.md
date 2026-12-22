---
name: api-development
description: Design and change HTTP/WebSocket contracts and bridge commands without breaking clients.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: api; endpoint; bridge command; websocket; protocol; json contract
  phase: implement
---

# API and Contract Development

## Contract first

Write the shape before the implementation:

- request: command/route, required and optional fields, types, limits,
- response: success payload, error payload, and the error categories,
- streaming: event names, ordering guarantees, terminal event.

For KRYTH, the contract lives in `kryth/bridge/protocol.py`, is mirrored to
`apps/desktop/src/types/bridge.ts` by `scripts/generate_protocol_types.py`, and is
described by `python -m kryth.bridge --describe`. Update all three together.

## Compatibility rules

- Additive changes are safe: new optional field, new event type, new command.
- Renaming/removing a field or changing a type is a breaking change — version the
  protocol or keep both fields during a transition.
- Never change the meaning of an existing field silently.
- Unknown fields must be ignored, not rejected, by clients.

## Response discipline

- Every command returns exactly one terminal result: `ok` with `data`, or
  `ok: false` with a user-safe `message`. Never leave a request unanswered.
- Errors carry a category and whether retrying can help (`error_retryable`).
- Validate input early and reject with a message that names the offending field.
- Never echo secrets, tokens, or full file contents in errors or events.
- Bound payload size; paginate lists and truncate logs with an explicit marker.

## Idempotency and ordering

- Requests carry an `id`; results echo it. Retries must be safe or explicitly
  rejected as duplicates.
- Events carry a monotonic `seq` where order matters, so a reconnecting client can
  detect gaps.
- Long operations emit progress; they do not block the caller without a heartbeat.

## Testing the contract

```
rtk py -3 -m pytest tests -k "protocol or bridge" -q
rtk py -3 scripts/generate_protocol_types.py && git diff --exit-code -- apps/desktop/src/bridge/types.ts docs/protocol-schema.json
python -m kryth.bridge --describe
```

Test: valid request, invalid request, unauthorized/denied path, and the error
payload shape. A contract change without a test of the new field is incomplete.
