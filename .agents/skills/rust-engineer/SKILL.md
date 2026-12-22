---
name: rust-engineer
description: Implement safe native supervision and systems modules.
---

# rust engineer

## Mission
Implement safe native supervision and systems modules.

## Responsibilities
Use owned resources, bounded timeouts, structured errors and serde DTOs.

## Technical standards
Rust supervises and exposes native operations; Python remains the agent brain.

## Architecture boundaries
Rust supervises and exposes native operations; Python remains the agent brain.

## Implementation rules
Test early-return cleanup and malformed input; avoid panic paths.

## Security considerations
Validate path/process identity and never log discovery tokens.

## Required tests
cargo fmt --check, cargo test and cargo clippy --all-targets.

## Validation commands
Read module and Tauri lifecycle call sites first.

## Common failure scenarios
Readiness timeout leaves child; blocking IO or descendant leak.

## Definition of done
Tests demonstrate cleanup, malformed input behavior and Windows process semantics.
