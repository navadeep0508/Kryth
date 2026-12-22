# KRYTH Release Readiness Audit

## Dependency map

React Frontend -> Tauri IPC/Commands/Events -> Rust Native Backend -> Python Sidecar/Bridge -> Python Agent Engine -> Tools/Workspace/Approval

## Feature matrix

| Feature | Frontend | Rust | Python | Persistence | Tests | Status |
|---|---|---|---|---|---|---|
| Agent streaming | ConversationPanel | bridge | service | session metadata | unit | IMPLEMENTED (live desktop unverified) |
| Agent cancellation | UI controls | bridge | service | n/a | unit | IMPLEMENTED |
| Sidecar lifecycle | bridgeStore | sidecar | bridge | discovery file | unit | IMPLEMENTED |
| Terminal | TerminalPanel | terminal (pipes) | n/a | n/a | unit | PARTIAL (not ConPTY) |
| File explorer | FileExplorerPanel | workspace | n/a | n/a | unit | IMPLEMENTED |
| Git | GitPanel | git | n/a | n/a | unit | PARTIAL |
| Browser | BrowserPanel | browser | browser engine | prefs | unit | IMPLEMENTED (advanced features missing) |
| Settings | SettingsModal | n/a | service | store | unit | PARTIAL |
| Credentials | SettingsModal | n/a | service | not secure | unit | PARTIAL |
| MCP | ExtensionsWindow | n/a | mcp | config | unit | IMPLEMENTED |
| Session restoration | store | n/a | service | partial | unit | PARTIAL |
| Packaging | tauri config | sidecar bundle | PyInstaller | n/a | none | NOT VERIFIED |

## P0 risks

- Terminal uses redirected pipes, not ConPTY.
- Real agent streaming in desktop not verified.
- Credential storage not secure.
- Packaging/installer not verified.

## P1 risks

- Git integration incomplete.
- Browser bookmarks/history/downloads missing.
- Filesystem writes not atomic (fixed in this pass).
- MCP OAuth interactive flow missing.

## Recommended order

1. Agent streaming/sidecar reliability.
2. ConPTY terminal.
3. Persistence/secure credentials.
4. Filesystem security.
5. Git integration.
6. Browser completeness.
7. MCP OAuth.
8. Packaging.
