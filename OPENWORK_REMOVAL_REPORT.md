# OpenWork Removal Report

## Removed Infrastructure, Packages & Modules

| Category | Removed Items | Replacement / Outcome |
|---|---|---|
| OpenWork Cloud & Den Auth | `src/app/cloud/*`, `src/app/lib/den*`, `src/react-app/domains/cloud/*`, `src/app/lib/enterprise*`, `src/app/lib/free*`, `src/app/lib/gateway*`, `src/app/lib/device-login*` | Removed completely. KRYTH starts and runs locally without any cloud sign-in or org onboarding. |
| OpenWork Server & OpenCode SDK | `src/app/lib/opencode*`, `src/app/lib/openwork-*`, `src/services/krythOpenWorkRouter.ts`, `src/services/krythDesktopBridge.ts`, `@opencode-ai/sdk` in `package.json` | Replaced with direct `krythClient` (`kryth-bridge` WebSocket/Channel) and `krythNative` (`src-tauri` IPC). |
| OpenWork Remote Workers & Devices | `src/react-app/domains/devices/*`, `src/react-app/domains/remote-threads/*`, `src/react-app/domains/cloud-coding/*` | Removed completely. KRYTH manages local sessions and subagents directly. |
| Computer Use (CUA) & Remote Desktop | `src/react-app/domains/session/computer/*`, `packages/computers`, `packages/remote-desktop`, `@novnc/novnc` | Removed completely. Computer Use is explicitly **NOT IMPLEMENTED** (future milestone). |
| OpenWork Telemetry & Analytics | `src/app/lib/analytics*`, `packages/product-analytics`, `packages/telemetry-contracts` | Removed completely. Zero external analytics or PostHog traffic. |
| OpenWork Workspace Packages & Apps | `packages/*` (`artifacts`, `browser-tabs`, `install-config`, `managed-deployments`, `types`, `ui`, `workbook`), `src/react-app/domains/apps/*`, `automations/*`, `dashboard/*`, `openwork-automation-proposal.tsx` | Replaced with KRYTH-owned React components & retained UI primitives (`src/components/ui/*`, `src/components/tools/*`). |
| OpenWork Shell / Electron IPC | `src/react-app/shell/*`, `src/react-app/kernel/*`, `src/react-app/infra/*`, `src/app/lib/desktop*`, `window.__OPENWORK_ELECTRON__` | Replaced with `src/kryth/*` and Tauri 2 native APIs (`@tauri-apps/api`, `@tauri-apps/plugin-dialog`). |
