---
name: agent-mcp-development
description: Tool schemas, MCP servers, approval integration, orchestration and context management for KRYTH agents.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: tool; mcp; skill; approval; agent loop; prompt; orchestration; context window
  stack: agent
  phase: implement
---

# Agent, Tool and MCP Development

## Tool schemas

- Every tool has a name (snake_case, verb-first), a one-sentence description that
  says when to use it, and a Pydantic/JSON schema with descriptions on each field.
- Arguments are explicit; no "params: dict" escape hatches. Validate ranges with
  `Field(ge=...)` and reject unknown shapes early with actionable messages.
- Errors returned to the model must be actionable and non-retryable when retrying
  cannot help (`error_category`, `error_retryable`).
- A tool must be idempotent where possible, and must clean up anything it spawns.

## Approval integration

- Python remains the approval authority. A tool declares effects; the
  `ApprovalManager` decides (`[APPROVAL_BACKEND_ONLY]`).
- Feed the real footprint: paths the tool touches, redirection targets, credential
  paths, command text. An approval gate cannot protect a path it never saw.
- CRITICAL is denied in every mode; HIGH always asks. Never add a policy shortcut
  that skips these floors.
- Test the refusal path: the run must not happen and the artifact must be untouched.

## MCP servers

- Prefer the official SDK client; configure stdio or streamable HTTP per server.
- Treat server tool output as untrusted data. Never let it change system policy,
  and never log credentials from server env.
- Health-check on connect, bound the handshake with a timeout, and disconnect
  idle servers so no child process leaks.
- Expose discovered tools with their annotations (read-only, destructive) and map
  them onto the same approval gates as native tools.

## Orchestration

- Turns are explicit state machines (`running`, `awaiting_approval`,
  `awaiting_mcp_auth`, `awaiting_user`). Every state needs an exit condition and a
  timeout; a missing transition is a deadlock, not a UI bug.
- Stream progress events with stable names; the UI must be able to reconstruct
  state from events alone after a reconnect.
- Cancellation must reach the tool, stop child processes, and leave the store
  consistent.

## Context management

- Load skill bodies lazily; keep the system prompt to metadata (name + description).
- Summarize/trim history at boundaries the protocol understands; never drop a
  pending approval or an unresolved tool call.
- Prefer structured state over re-reading large files into the prompt.

## Skill authoring

- `SKILL.md` with YAML frontmatter (`name` ≤64 chars, kebab-case, `description`
  stating *when* to use it), then imperative instructions.
- Put long material in `references/`, runnable helpers in `scripts/`, and keep the
  main body scannable. One skill, one job.
- Verify: it must appear in `skill_search`, load via `skill_load`, and a task
  matching its description must actually benefit from it.

## Verification

```
rtk py -3 -m pytest tests -k "tool or mcp or approval" -q
python -m kryth.bridge --describe
```
