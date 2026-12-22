# KRYTH Desktop — Implementation Progress Log

## 2026-11-28 — Complete Product & Backend Integration Pass
- **Rust (`apps/desktop/src-tauri/src/`)**:
  - `workspace/mod.rs` & `lib.rs`: Added `SkillSummary` and `workspace_list_skills` Tauri command to scan `.agents/skills/*/SKILL.md` with YAML frontmatter parsing + unit test `test_list_workspace_skills_parses_frontmatter`.
  - Verified with `cargo fmt -- --check`, `cargo test --offline` (**22 passed, 0 failed**), `cargo clippy --offline --all-targets -- -D warnings` (0 warnings).
- **Bridge Client, Store, & Hook (`apps/desktop/src/`)**:
  - `types/bridge.ts`, `bridge/client.ts`, `store/bridgeStore.ts`, `hooks/useBridge.ts`: Wired `list_tools`, `list_mcp`, `list_checkpoints`, `save_checkpoint`, `rewind_checkpoint`, `compact_context`, `get_stats`, and `get_doctor` to `kryth/bridge/service.py`.
- **UI & Workflow Components (`apps/desktop/src/`)**:
  - `components/SplashScreen.tsx`: Real sidecar boot progress and `Runtime Recovery Required` card (`Retry Connection`, `Restart Sidecar`, `Change Folder`).
  - `components/SetupWizard.tsx`: Resumable 3-step onboarding (`get_doctor`, `list_providers`, `set_provider`, `fetch_models`, `set_model`, `set_approval_policy`, native folder picker).
  - `panels/ExtensionsPanel.tsx`: Workspace Skills (`workspace_list_skills`), MCP Servers (`list_mcp`), and Registered Tools (`list_tools`).
  - `panels/IntelligencePanel.tsx`: Context window budget & compaction (`compact_context`), Checkpoints (`list_checkpoints`, `save_checkpoint`, `rewind_checkpoint`), and Diagnostics (`get_doctor`, `get_stats`).
  - `components/PromptInput.tsx`, `components/RightWorkspacePane.tsx`, `components/IconRail.tsx`, `App.tsx`: Integrated `/clear`, `/compact`, `/status`, `/help` slash commands, `SplashScreen`, `SetupWizard`, `ExtensionsPanel`, and `IntelligencePanel`.
- **Regression & Release Build**:
  - Desktop frontend: `npm run type-check`, `npm test` (4 files / 12 passed), `npm run build` (`1.28s`).
  - Python: `rtk python -m pytest -q --tb=short` (**499 passed, 1 skipped**, `29.06s`).
  - TUI: isolated Bun 1.4.5 `bun test` (**29 pass, 0 fail**, 142 `expect()`, `2.25s`).
  - `npm run tauri:build`: Compiled `kryth-desktop.exe` (`8,692,224` bytes, SHA-256 `8E25F8F849E64B77FB890D311E9D34AB296AA92671E230349FC30CA674440274`); `makensis` hit `Access is denied. (os error 5)`.
