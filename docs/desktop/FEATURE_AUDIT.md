# KRYTH Desktop — Feature Audit

| Area | Feature | Backend / Native Binding | Status |
|---|---|---|---|
| Startup & Recovery | `SplashScreen` & `restart_bridge` | Tauri `start_bridge` / `restart_bridge` | Implemented |
| Onboarding | Resumable 6-step flow: Welcome, Workspace, AI provider, Permissions, Preferences, Verification | `get_doctor`, `list_providers`, `set_provider`, `fetch_models`, `set_model`, `set_approval_policy`; theme (`kryth_theme`) and startup preference (`kryth.startup`) | Implemented |
| Theme & Layout | Codex-inspired light theme + dark toggle | CSS variables (`index.css`), `IconRail`, `Sidebar`, `RightWorkspacePane` | Implemented |
| Chat & Streaming | Real-time streaming, tool cards, plan panel, `/clear`, `/compact`, `/status`, `/help` | `submit_prompt`, `interrupt`, `clear_session`, `compact_context` | Implemented |
| Approvals | Modal approval dialog (`allow_once`, `allow_session`, `reject`) | `approval_request` / `approval_response` | Implemented |
| Sessions | List, resume, delete, new chat | `list_sessions`, `resume_session`, `delete_session`, `clear_session` | Implemented |
| Files & Editor | Tree, create, rename, delete, Monaco edit/save/diff | `workspace_list_directory`, `workspace_read_file`, `workspace_write_file`, `workspace_create_*`, `workspace_rename_entry`, `workspace_delete_entry` | Implemented |
| Search | Workspace text search | `workspace_search` | Implemented |
| Git | Status, diff, stage, unstage, commit | `git_status`, `git_diff`, `git_stage`, `git_unstage`, `git_commit` | Implemented |
| Extensions | Workspace skills, MCP servers, registered tools | `workspace_list_skills`, `list_mcp`, `list_tools` | Implemented |
| Intelligence | Context budget, compaction, checkpoints, stats, doctor | `compact_context`, `list_checkpoints`, `save_checkpoint`, `rewind_checkpoint`, `get_stats`, `get_doctor` | Implemented |
| Packaging | Standalone PyInstaller bridge + Tauri NSIS | `kryth-bridge-x86_64-pc-windows-msvc.exe`, `KRYTH_0.1.0_x64-setup.exe` | Verified / Re-building |
