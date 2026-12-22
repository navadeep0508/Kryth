# KRYTH Desktop — Backend Capability Matrix

| Feature | Real Backend API | UI Connected | Integration / Unit Test |
|---|---|---|---|
| Task creation & reset | `clear_session` | `Sidebar.tsx` (`+ New Task`), `App.tsx` | Python `test_bridge_service.py` |
| Session history & resume | `list_sessions`, `resume_session`, `get_session_history`, `delete_session` | `Sidebar.tsx`, `useBridge.ts` | Rust `live_python_sidecar_...`, M8 probe |
| Agent message & streaming | `submit_prompt`, `text_delta`, `text_complete`, `agent_end` | `PromptInput.tsx`, `ConversationPanel.tsx` | M8/M9/M10 live probes |
| Tool execution | `tool_call_start`, `tool_call_complete` | `ConversationPanel.tsx` (expandable details + View Diff) | M8/M9 live probes |
| Approval | `approval_request`, `approval_response` (`request_id`, `action`) | `ApprovalDialog.tsx` (`Allow Once`, `Allow Session`, `Reject`) | M8 live reject/approve probe |
| File read/write/create/delete | `workspace_list_dir`, `workspace_read_file`, `workspace_write_file`, `workspace_create_file`, `workspace_create_dir`, `workspace_delete` | `FileExplorerPanel.tsx`, `EditorPanel.tsx` | Rust `workspace::tests`, `EditorPanel.test.tsx` |
| Workspace search | `workspace_search` | `SearchPanel.tsx` | Rust `workspace::tests` |
| Terminal | `terminal_spawn`, `terminal_write`, `terminal_kill` | `TerminalPanel.tsx` (xterm.js) | Tauri IPC |
| Git | `git_status`, `git_diff`, `git_stage`, `git_unstage`, `git_commit` | `GitPanel.tsx`, `EditorPanel.tsx` (DiffEditor) | Rust `git::tests` |
| Model & provider settings | `list_providers`, `fetch_models`, `set_provider`, `set_model`, `set_approval_policy` | `SettingsModal.tsx`, `Header.tsx` | TypeScript + Python bridge tests |
| Browser | Python `browser_*` tools invoked by agent | `ConversationPanel.tsx` tool badges | Python `test_browser_*.py` (54 passed) |
