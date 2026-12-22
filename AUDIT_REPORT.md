# Forensic Audit Report — KRYTH Independent Desktop Reconstruction

## 1. Scope & Methodology

This audit covers:
1. **Original KRYTH Repository (`C:\Users\navadeep\Documents\projects\kryth`)**: Python agent engine (`agent/`, `client/`, `config/`, `context/`, `hooks/`, `prompts/`, `safety/`, `tools/`, `utils/`), WebSocket/stdio bridge (`kryth/bridge/`), and Rust/Tauri 2 Windows shell (`apps/desktop/src-tauri/`).
2. **OpenWork-Derived Desktop Frontend (`apps/desktop/src/` & `apps/desktop/packages/`)**: React 19 + TypeScript + Vite 6 + Tailwind v4 UI copied from `different-ai/openwork` (`apps/app/src`).

---

## 2. Classification Legend

- **P0**: Prevents independent startup or triggers runtime crashes without OpenWork infrastructure.
- **P1**: OpenWork Cloud, Den, authentication, remote-worker, or telemetry dependency.
- **P2**: Backend/runtime coupling to OpenWork Server / OpenCode SDK instead of KRYTH Bridge.
- **P3**: Frontend/UI dependency on OpenWork CUA, cloud tabs, or missing KRYTH features.
- **P4**: Branding, unused files, and dead code.

---

## 3. Findings Table

| Severity | Exact File Path | Line(s) | Functionality | Runtime Impact | Action Required | Replacement | Verification |
|---|---|---|---|---|---|---|---|
| **P0** | `apps/desktop/src/react-app/shell/desktop-runtime-boot.ts` | 103–190 | Polls `openworkServerInfo` / `runtimeBootstrap` for an external OpenWork Node server | Blocks startup with *"OpenWork couldn't start"* overlay when OpenWork server is absent | Remove `DesktopRuntimeBoot` OpenWork server polling | KRYTH `krythBoot` waiting on `start_bridge` + `bridge_connect` health | `vitest` + Tauri launch |
| **P0** | `apps/desktop/src/react-app/domains/settings/extension-items.ts` | 269, 307, 367 | `Object.values(input.importedCloudPlugins)` | Throws `TypeError: Cannot convert undefined or null to object` in Settings | Remove OpenWork Cloud plugin import state | KRYTH-native Settings (MCP + Skills + Providers) | `vitest` + Settings render |
| **P0** | `apps/desktop/src/react-app/domains/settings/pages/openwork-models-row.ts` | 25 | `input.disabledProviders.includes("openwork")` | Throws `TypeError` when `/config` lacks `disabled_providers` | Remove OpenWork Models provider row | KRYTH `SetupWizard` providers + `fetch_models` | `vitest` + Model picker render |
| **P0** | `apps/desktop/src-tauri/src/bridge/mod.rs` | 616 | `SidecarManager::wait_for_health(&data_root_str, Some(pid))` | `cargo test` fails to compile (`E0061`: missing `stderr_lines` arg) | Update test call to pass `Arc::new(Mutex::new(Vec::new()))` | Updated unit test | `cargo test` |
| **P0** | `apps/desktop/src-tauri/src/sidecar/mod.rs` | 707, 730, 768, 807 | `DiscoveryFile` test initializers & `wait_for_health` | `cargo test` fails to compile (`E0063`: missing `status` field, `E0061`) | Update test fixtures with `status: Some("ready".into())` and `stderr_lines` | Updated unit tests | `cargo test` |
| **P1** | `apps/desktop/src/app/lib/den.ts` & `src/react-app/domains/cloud/*` | 1–4806 | OpenWork Den auth, `app.openworklabs.com`, org onboarding, enterprise activation | Attempts cloud sign-in / hosted URLs | Remove `domains/cloud/`, `app/cloud/`, `app/lib/den*` | Local-only KRYTH workspace (no login required) | Network-isolation audit |
| **P1** | `apps/desktop/src/app/lib/analytics.ts` & `analytics-key.ts` | 1–160 | PostHog telemetry (`us.i.posthog.com/batch/`) | Sends product analytics externally | Remove PostHog & `@openwork/product-analytics` | Local diagnostic logs only | Bundle grep + network check |
| **P1** | `apps/desktop/src/react-app/domains/devices/*` & `remote-threads/*` | All | OpenWork remote workers, Den device reporting, cloud coding threads | Exposes non-existent remote workers | Remove `domains/devices/`, `domains/remote-threads/`, `domains/cloud-coding/` | Local KRYTH sessions + subagents | UI navigation check |
| **P2** | `apps/desktop/src/app/lib/opencode.ts` & `openwork-server.ts` | All | `@opencode-ai/sdk/v2/client` + OpenWork Server HTTP/SSE client | Requires loopback HTTP/SSE adapter (`krythOpenWorkRouter.ts`) | Replace with direct `krythClient` + `useKrythStore` + `krythNative` | `src/services/krythClient.ts` & `krythStore.ts` | Bridge contract tests |
| **P2** | `apps/desktop/src/react-app/domains/session/computer/*` & `packages/computers` | All | OpenWork Computer Use (CUA) UI & `@openwork/remote-desktop` | Out-of-scope CUA controls and `@novnc/novnc` dependency | Remove CUA UI and `packages/computers` / `packages/remote-desktop` | Explicitly excluded (`NOT IMPLEMENTED`) | Bundle & UI audit |
| **P3** | `apps/desktop/src/react-app/domains/session/panel/side-panel.tsx` | 237–588 | Built-in browser panel delegates to Electron `WebContentsView` | No DOM selector inspection (`window.__krythDom` / `window.__krythVisual`) | Wire KRYTH WebView2 browser + DOM Selector Inspector | `KrythBrowserView` + `KrythDomSelectorInspector` | Browser integration test |
| **P3** | `apps/desktop/src/app/index.css` | 136–213 | OpenWork `--dls-*` slate palette (`#011627` accent) | Diverges from KRYTH Apple-inspired palette (`#F5F5F7`, `#0071E3`) | Unify `--dls-*` and `--kryth-*` tokens in `src/styles/tokens.css` | KRYTH Master Design System (`design-system/kryth/MASTER.md`) | CSS token audit |
| **P4** | `apps/desktop/src/i18n/locales/*.ts`, `package.json`, `packages/*` | Various | OpenWork branding strings, unused workspace packages (`@openwork/remote-desktop`, `@openwork/computers`) | Residual OpenWork references & unused bundle weight | Remove unused OpenWork packages & rewrite shell cleanly as KRYTH | KRYTH-owned desktop shell | Production build + grep |
