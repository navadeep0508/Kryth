# Rule: CREDENTIALS_NEVER_LOGGED

**Priority:** CRITICAL — Security constraint

## Rule

The `service_token` is a 32-byte URL-safe random secret. It MUST NEVER be:
- Logged to any file or console
- Stored in React state that is serialized to localStorage
- Included in error messages
- Exposed via any HTTP endpoint
- Included in Tauri event payloads to the renderer

The token is ONLY used:
- In the discovery file (user-only permissions, Windows ACL)
- In the `x-kryth-service-token` HTTP header
- In the `?token=` WebSocket query parameter (over loopback only)

## Implementation

- In Rust: read token from discovery file, pass in-memory only
- In TypeScript: receive token via Tauri `invoke` only, never store in state
- In Python: `secrets.token_urlsafe(32)` — never log it
