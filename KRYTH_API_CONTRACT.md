# KRYTH API Contract (`kryth-bridge` & `src-tauri`)

## 1. Python Bridge Protocol (`protocol: "1.0"`, `kryth/bridge/protocol.py` & `service.py`)

### Inbound Commands (`CommandRequest`: `{ protocol, type, payload, id }`)

- **Lifecycle & State**: `initialize`, `reconnect`, `get_state`, `get_config`, `get_stats`, `get_doctor`, `list_tools`, `compact_context`, `get_onboarding_state`, `complete_onboarding`, `shutdown`
- **Agent Execution**: `submit_prompt`, `interrupt`, `set_mode`, `set_thinking`, `set_cwd`
- **Interactive Gates**: `submit_user_input`, `plan_review_response`
- **Sessions**: `list_sessions`, `get_session_history`, `resume_session`, `rename_session`, `delete_session`, `clear_session`
- **Shadow-Git Checkpoints**: `list_checkpoints`, `save_checkpoint`, `rewind_checkpoint`, `diff_checkpoint`
- **SQLite FTS5 Memory**: `list_memories`, `search_memories`, `delete_memory`
- **Providers & Models**: `list_providers`, `set_provider`, `remove_provider`, `fetch_models`, `set_model`, `test_connection`
- **MCP Servers**: `list_mcp`, `add_mcp`, `update_mcp`, `remove_mcp`, `toggle_mcp`, `test_mcp`
- **AgenticSkills**: `list_skills`, `toggle_skill`, `install_skill`, `remove_skill`
- **Browser Agent**: `set_browser_mode`, `set_browser_paused`, `set_browser_target`, `set_browser_extension_config`, `get_browser_extension_status`, `cancel_browser_task`, `pause_browser_task`, `resume_browser_task`, `browser_action_response`

### Outbound Events (`BridgeEvent`: `{ protocol, type, seq, timestamp, data, request_id }`)

- `session_ready`, `state_snapshot`, `session_switched`, `command_result`, `shutdown_ack`
- `agent_start`, `reasoning_delta`, `reasoning_complete`, `text_delta`, `text_complete`, `turn_complete`, `agent_error`
- `tool_call_start`, `tool_call_complete` (includes `FileDiffAttachment` & `TerminalOutputAttachment`)
- `plan_updated`, `context_budget`, `compaction_done`
- `user_input_required`, `user_input_resolved`
- `mode_changed`, `approval_policy_changed`, `model_changed`, `thinking_changed`, `checkpoint_saved`
- `browser_action_request`, `browser_action_response`, `browser_mode_changed`, `browser_paused_changed`

## 2. Rust Tauri 2 IPC Commands (`apps/desktop/src-tauri/src/lib.rs`)

- **Bridge Supervision**: `start_bridge`, `stop_bridge`, `restart_bridge`, `get_bridge_status`, `bridge_connect`, `bridge_send`, `bridge_disconnect`
- **Workspace**: `workspace_list_dir`, `workspace_read_file`, `workspace_read_file_base64`, `workspace_write_file`, `workspace_create_file`, `workspace_create_dir`, `workspace_rename`, `workspace_delete`, `workspace_search`, `workspace_run_tests`
- **Git & Worktrees**: `git_status`, `git_diff`, `git_stage`, `git_unstage`, `git_commit`, `git_discard`, `worktree_list`, `worktree_create`, `worktree_diff`, `worktree_merge`, `worktree_cherry_pick`, `worktree_remove`, `worktree_cleanup_all`
- **Terminal (ConPTY)**: `terminal_spawn`, `terminal_write`, `terminal_resize`, `terminal_kill`
- **Inbuilt WebView2 & CDP Browser**: `browser_navigate`, `browser_switch_tab`, `browser_close_tab`, `browser_list_tabs`, `browser_clear_data`, `browser_close`, `browser_action`, `browser_cdp_get_document_cmd`, `browser_cdp_set_file_input_cmd`, `browser_css_get_matched_styles`, `browser_css_matched_styles_for_selector`, `browser_css_get_style_sheet_text`, `browser_cdp_events`, `browser_cdp_subscriptions`, `browser_pick_file`, `browser_visual_mode`, `browser_visual_clear`, `browser_visual_refresh`, `browser_visual_preview`, `browser_visual_viewport`, `browser_verify_source`, `browser_verify_css_source`, `browser_report_selection`, `browser_report_result`, `browser_set_input_lock`
- **OS**: `clipboard_write_text`, `open_external_url`
