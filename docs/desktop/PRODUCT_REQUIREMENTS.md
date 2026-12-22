# KRYTH Desktop — Product Requirements

## 1. Product Vision
KRYTH Desktop is a production Windows (cross-platform-capable) AI coding desktop application powered by the existing KRYTH Python agent runtime via a Rust/Tauri 2 native shell and a React + TypeScript light-theme workspace inspired by OpenAI Codex Desktop.

## 2. Core User Workflows
1. **Launch & Boot**: Splash/recovery screen tracks real Python sidecar startup (`start_bridge`, `restart_bridge`) and surfaces actionable recovery controls on failure.
2. **First-Run Onboarding**: Resumable six-step flow (`Welcome`, `Workspace`, `AI provider`, `Permissions`, `Preferences`, `Verification`). It verifies bridge readiness first, configures workspace and provider (`get_doctor`, `set_provider`, `fetch_models`, `set_model`), maps the chosen permission profile to the runtime approval policy (`set_approval_policy`), saves theme and startup behavior, and runs real environment checks before the workspace opens.
3. **Repository & Session Management**: Open local repositories via native folder dialog, switch recent workspaces, create/resume/delete sessions (`list_sessions`, `resume_session`, `delete_session`, `clear_session`).
4. **Codex-Inspired Conversation Workspace**: Light-theme default (`:root` light variables with optional dark mode toggle), streaming assistant responses, tool call cards, inline diffs, plan/step checklist, and slash commands (`/clear`, `/compact`, `/status`, `/help`).
5. **Human-in-the-Loop Approvals**: Backend-enforced `approval_request` / `approval_response` (`allow_once`, `allow_session`, `reject`) with diff/command preview.
6. **Integrated Developer Tools**: File Explorer (create/rename/delete/open), Monaco Editor (edit/save with conflict detection & diff view), Workspace Search, Git Panel (status, stage, unstage, diff, commit), Embedded Terminal, Extensions (`workspace_list_skills`, `list_mcp`, `list_tools`), and Intelligence (`context_budget`, `compact_context`, checkpoints save/rewind, `get_doctor`, `get_stats`).
