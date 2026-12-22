# Runtime integration

## Existing engine
The existing Python KRYTH package remains the intelligence layer. Desktop integration uses `python -m kryth.bridge`; do not reimplement agent/session/tool behavior in Rust or TypeScript.

## Current bridge entry points
`kryth.bridge.__main__` supports `--ws`, `--stdio`, `--describe`, `--cwd` and `--data-root`. Desktop discovery is written as `bridge.discovery.json` inside the resolved data root. The Rust adapter has been adjusted to the exact filename and Python camelCase fields; Rust execution is currently blocked by unavailable Cargo dependencies.

## Intended lifecycle
1. Rust starts the packaged bridge with explicit cwd/data-root and owns the child.
2. Python initializes existing services and publishes authenticated discovery metadata.
3. Rust validates discovery and readiness against process identity and epoch.
4. The desktop establishes an authenticated loopback connection and validates protocol data.
5. On crash, timeout or close, Rust terminates and reaps the child tree; session recovery uses a fresh snapshot.

## Current gaps
The packaged `externalBin`/resource strategy is not configured; runtime readiness and cleanup behavior have not passed Cargo tests or a Windows launch. `lib.rs` exposes discovery data to the frontend, including the token; keeping it in a React ref only avoids a state store and does not satisfy the stronger goal of keeping credentials out of the renderer. A Rust-held authenticated transport/proxy or equivalent design is required before security acceptance.

## Validation
Require bridge unit/contract tests, Rust sidecar tests, CLI/stdio regression, real sidecar launch, identity validation, timeout/crash cleanup, and Windows shutdown verification.
