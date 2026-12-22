# KRYTH Backend Integration Matrix

| Subsystem | Backend Interface | Transport | Frontend Adapter Method | Persisted Store / Config |
|---|---|---|---|---|
| Bridge Lifecycle | `start_bridge`, `stop_bridge`, `restart_bridge`, `get_bridge_status` | Tauri IPC | `krythClient.connect()`, `restartBridge()` | `bridge.discovery.json` in OS data root |
| Bridge Auth & Channel | `bridge_connect`, `bridge_send`, `bridge_disconnect`, `/ws` | Tauri Channel / WS | `KrythBridgeClientImpl` | Ephemeral service token in Rust/memory |
| Prompt & Turn Loop | `submit_prompt`, `interrupt`, `set_mode`, `set_approval_policy`, `set_thinking` | Bridge RPC | `krythClient.submitPrompt`, `interrupt`, `setMode`, `setApprovalPolicy`, `setThinking` | Session JSONL + `config.toml` |
| Approvals & Input | `approval_response`, `submit_user_input`, `plan_review_response` | Bridge RPC | `krythClient.respondApproval`, `submitUserInput`, `respondPlanReview` | `safety/audit.py` |
| Sessions | `list_sessions`, `get_session_history`, `resume_session`, `rename_session`, `delete_session`, `clear_session` | Bridge RPC | `krythClient.*Session*` | `.kryth/sessions/` |
| Checkpoints | `list_checkpoints`, `save_checkpoint`, `rewind_checkpoint`, `diff_checkpoint` | Bridge RPC | `krythClient.*Checkpoint*` | `shadow_git/` |
| Memory | `list_memories`, `search_memories`, `delete_memory` | Bridge RPC | `krythClient.*Memor*` | SQLite FTS5 (`memory/*.sqlite`) |
| Providers & Models | `list_providers`, `set_provider`, `remove_provider`, `fetch_models`, `set_model`, `test_connection` | Bridge RPC | `krythClient.*Provider*`, `fetchModels`, `setModel`, `testConnection` | OS Keyring + `config.toml` |
| MCP | `list_mcp`, `add_mcp`, `update_mcp`, `remove_mcp`, `toggle_mcp`, `test_mcp` | Bridge RPC | `krythClient.*Mcp*` | `config.toml` `[mcp_servers]` |
| Skills | `list_skills`, `toggle_skill`, `install_skill`, `remove_skill` | Bridge RPC | `krythClient.*Skill*` | `.agents/skills/` + `config.toml` `[skills]` |
| Browser & DOM | `browser_navigate`, `browser_action`, `browser_switch_tab`, `browser_close_tab`, `browser_list_tabs`, `browser_visual_*`, `browser_cdp_*`, `set_browser_*`, `*_browser_task` | Tauri IPC + Bridge RPC | `krythNative.browser*`, `krythClient.*Browser*` | Tab state + `kryth-captures/` |
| Terminal | `terminal_spawn`, `terminal_write`, `terminal_resize`, `terminal_kill` | Tauri IPC + Channel | `krythNative.terminal*` | Windows ConPTY |
| Workspace & Git | `workspace_*`, `git_*`, `worktree_*` | Tauri IPC | `krythNative.*` | Local filesystem & `.git` |
