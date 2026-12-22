# Third-Party Licenses

## OpenWork (different-ai/openwork)

KRYTH Desktop's frontend UI, layout, components, and styling are derived from
OpenWork (https://github.com/different-ai/openwork).

- Copyright: Copyright (c) 2026 Different AI, Inc.
- License: MIT License
- Full license text: see `LICENSE-OPENWORK` in the repository root.

Modifications for KRYTH:

- OpenWork's OpenCode/Den HTTP transport was bridged to KRYTH's Python bridge
  (`kryth-bridge`) and Rust Tauri v2 shell (`src-tauri`) via `src/services/krythClient.ts`,
  `src/services/krythStore.ts`, and `src/services/krythDesktopBridge.ts`.
- KRYTH's inbuilt browser agent viewport, action timeline, and takeover controls
  were integrated via `src/services/KrythBrowserAgentPanel.tsx`.
- Application branding and entry copy were updated to KRYTH ("Think. Build. Execute. Verify.").
