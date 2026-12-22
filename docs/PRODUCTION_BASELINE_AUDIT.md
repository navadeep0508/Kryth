# KRYTH Desktop — Production Baseline Audit

Date: 2026-11-28  
Branch: `feature/desktop`

---

## Findings Before Master Production Pass

1. **Appearance & Layout**: The desktop UI rendered a dark (`#000000`) three-column dashboard (`Files | Conversation | Editor` + `Terminal`) with a narrow chat column and no Welcome screen when `cwd` was unset (`Connecting...` / `Disconnected` shown immediately on launch).
2. **Backend-Disconnected Screens**:
   - `SessionDrawer` only triggered `get_session_history` without calling `list_sessions`, `resume_session`, `delete_session`, or `clear_session`, and `useBridge.ts` did not hydrate messages from `command_result`.
   - `SettingsModal` only exposed `setMode`; `list_providers`, `fetch_models`, `set_provider`, `set_model`, and `set_approval_policy` were not connected.
   - `FileExplorerPanel` only supported listing/opening files; create file, create folder, delete, and workspace search were missing in Rust.
   - Git integration (`git_status`, `git_diff`, `git_stage`, `git_unstage`, `git_commit`) was not yet implemented.
3. **Working Foundation Preserved**:
   - Rust-owned authenticated WebSocket transport (`x-kryth-service-token`), `SidecarManager` (dev Python fallback + release `externalBin`), standalone `kryth-bridge-x86_64-pc-windows-msvc.exe`, and `currentUser` NSIS installer pipeline.
