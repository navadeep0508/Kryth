# ADR 0001: Tauri 2 desktop shell

Status: accepted as the project direction; release implementation remains incomplete.

## Context
KRYTH needs a Windows-first native desktop workspace around an existing Python agent and CLI. Electron would add a separate Node runtime and larger distribution footprint.

## Decision
Use Tauri 2 with Rust for native lifecycle and React/TypeScript for the workspace UI.

## Consequences
Native capabilities and commands must be explicitly allowlisted. Windows WebView2, Rust process behavior, Python bundling and installer lifecycle need target-platform validation. A working dev window alone does not prove release readiness.
