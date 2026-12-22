# ADR 0002: Preserve Python as the intelligence layer

Status: accepted and mandatory.

## Context
The repository already has agent, session, context, tool, browser, memory, approval and CLI systems.

## Decision
Keep those systems in Python. Desktop code consumes the bridge and stable public contracts; Rust handles native operations and does not reproduce reasoning.

## Consequences
Desktop changes must preserve `kryth` CLI/PyPI behavior and TUI compatibility. Integration tests must call the actual Python services. Protocol and sidecar adapters may evolve behind compatibility tests.
