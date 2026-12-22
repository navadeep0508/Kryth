# KRYTH Desktop — Implementation Roadmap

1. **M6–M9 Foundation (Completed)**: Sidecar lifecycle, authenticated WebSocket bridge, approval enforcement, session persistence, workspace isolation.
2. **M10–M10.3 Packaging & Reliability (Completed)**: Standalone PyInstaller bridge (`kryth-bridge-x86_64-pc-windows-msvc.exe`), Tauri `bundle.externalBin`, `currentUser` NSIS installer, CI workflow, TUI reliability fixes.
3. **Complete Product & Light-Theme UI Pass (Completed)**:
   - Rust Git & workspace CRUD/skill scanner commands.
   - Light-theme Codex-inspired layout (`IconRail`, `Sidebar`, `WelcomeView`, `RightWorkspacePane`, `PromptInput`, `ConversationPanel`, `SettingsModal`).
   - Full bridge command coverage (`list_tools`, `list_mcp`, `list_checkpoints`, `save_checkpoint`, `rewind_checkpoint`, `compact_context`, `get_stats`, `get_doctor`).
   - `SplashScreen`, `SetupWizard`, `ExtensionsPanel`, `IntelligencePanel`, and slash commands.
4. **Remaining Release Gate**:
   - Interactive Windows GUI acceptance & clean-machine (no dev tools) installer verification in a real Windows desktop session.
