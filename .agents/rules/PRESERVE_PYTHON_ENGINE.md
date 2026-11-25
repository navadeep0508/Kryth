# Rule: PRESERVE_PYTHON_ENGINE

**Priority:** CRITICAL — Non-negotiable

## Rule

The existing KRYTH Python agent engine is the source of truth for all AI agent intelligence.

You MUST NOT:
- Rewrite the agent loop (`agent/agent.py`)
- Rewrite the session (`agent/session.py`)
- Rewrite the tool registry (`tools/registry.py`)
- Rewrite or replace the approval manager (`safety/approval.py`)
- Rewrite the context manager (`context/manager.py`)
- Rewrite any existing tools in `tools/core/`, `tools/browser/`, or `tools/mcp/`
- Rewrite the bridge server (`kryth/bridge/`)
- Create a parallel agent engine in TypeScript, Rust, or any other language

You MAY:
- Add new tools to the registry
- Extend existing tools with new parameters
- Add new bridge RPC commands to `kryth/bridge/service.py`
- Add new event types to `kryth/bridge/protocol.py`
- Extend `kryth/bridge/server.py` with new endpoints

## Rationale

The Python engine has 496 passing tests, production usage, and 17+ milestones of carefully built functionality. Rewriting it would take months and would not improve the desktop experience.
