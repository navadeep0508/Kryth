# KRYTH Desktop — Implementation Progress

Last updated: 2026-11-28

| Feature | Status | Source Files | Backend Connection | Tests |
|---|---|---|---|---|
| Light-theme Codex-style design system | `AUTOMATED TESTED` | `index.css`, `workspaceStore.ts`, `App.tsx`, `Sidebar.tsx`, `WelcomeView.tsx` | N/A (UI) | `npm run type-check`, `npm test`, `npm run build` |
| Welcome & recent workspaces | `IMPLEMENTED` | `WelcomeView.tsx`, `Sidebar.tsx`, `workspaceStore.ts` | Native `dialog:open`, `start_bridge` | `workspaceStore.test.ts` |
| Task / session sidebar | `BACKEND CONNECTED` | `Sidebar.tsx`, `useBridge.ts`, `client.ts` | `list_sessions`, `resume_session`, `get_session_history`, `delete_session`, `clear_session` | `client.test.ts`, Python `test_bridge_service.py` |
| AI conversation & tool streaming | `BACKEND CONNECTED` | `ConversationPanel.tsx`, `PromptInput.tsx`, `useBridge.ts`, `bridgeStore.ts` | `submit_prompt`, `interrupt`, `text_delta`, `tool_call_start`, `tool_call_complete`, `agent_end` | `bridgeStore.test.ts`, M8/M9 live probes |
| Approval workflow | `BACKEND CONNECTED` | `ApprovalDialog.tsx`, `client.ts`, `App.tsx` | `approval_request`, `approval_response` (`allow_once`, `allow_session`, `reject`) | `bridgeStore.test.ts`, M8 live reject/approve probe |
| File explorer (create/delete/open) | `AUTOMATED TESTED` | `FileExplorerPanel.tsx`, `src-tauri/src/workspace/mod.rs` | `workspace_list_dir`, `workspace_read_file`, `workspace_create_file`, `workspace_create_dir`, `workspace_delete` | Rust `workspace::tests` (5 passed) |
| Monaco editor & diff review | `AUTOMATED TESTED` | `EditorPanel.tsx`, `src-tauri/src/workspace/mod.rs` | `workspace_write_file` (optimistic conflict check) | `EditorPanel.test.tsx`, Rust `workspace::tests` |
| Workspace text search | `AUTOMATED TESTED` | `SearchPanel.tsx`, `src-tauri/src/workspace/mod.rs` | `workspace_search` | Rust `test_create_rename_search_and_delete_workspace_entries` |
| Git integration | `AUTOMATED TESTED` | `GitPanel.tsx`, `src-tauri/src/git/mod.rs` | `git_status`, `git_diff`, `git_stage`, `git_unstage`, `git_commit` | Rust `git::tests` (2 passed) |
| Integrated terminal | `BACKEND CONNECTED` | `TerminalPanel.tsx`, `src-tauri/src/terminal/mod.rs` | `terminal_spawn`, `terminal_write`, `terminal_kill`, `terminal:output` | Manual / `tauri:dev` |
| Provider & model settings | `BACKEND CONNECTED` | `SettingsModal.tsx`, `useBridge.ts`, `client.ts` | `list_providers`, `fetch_models`, `set_provider`, `set_model`, `set_approval_policy` | TypeScript + Python bridge tests |
| Packaging & NSIS installer | `AUTOMATED TESTED` | `scripts/build_desktop_bridge.ps1`, `tauri.conf.json`, `.github/workflows/desktop-windows-release.yml` | Bundled `kryth-bridge` (`externalBin`) | `npm run tauri:build`, `m10_packaged_bridge_test.py` |
| Clean Windows VM & GUI acceptance | `BLOCKED` | `docs/M10_MANUAL_GUI_ACCEPTANCE.md` | — | No clean VM / GUI screenshot tool in session |
