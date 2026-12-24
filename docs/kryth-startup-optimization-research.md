# KRYTH Startup Optimization Research

**Scope:** Tauri 2 / Rust, Microsoft WebView2, Python (`kryth.bridge`), PyInstaller sidecar, and React/Vite frontend.

---

## 1. Evaluated Optimization Techniques

| Optimization | Current Bottleneck in KRYTH | Expected Benefit | Risk | Validation Method |
|---|---|---|---|---|
| **1. Pre-spawn sidecar in Rust `.setup()`** | `start_bridge` is only invoked after WebView2 creates, loads HTML/JS, mounts React, and runs `useKrythLifecycle` (`~502–827 ms` idle wait before sidecar even starts spawning) | **500–800 ms** overlapped from critical path | Low (must guard `bridge_lifecycle` mutex & reuse running sidecar) | `startup.log` `spawn_at` drops from `~550ms` to `<50ms`; `cargo test --lib` |
| **2. Decouple `kryth/bridge/__init__.py` & `agent/__init__.py` lazy imports** | `kryth.bridge` eagerly imports `KrythService` -> `agent.events` -> `agent/__init__.py` -> `agent.agent` (`2,413 ms` in `.venv`), loading `openai` (`1,385 ms`), `tools.browser.manager` (`565 ms`), and `tools.mcp.client` (`523 ms`) before WS binds | **1,500–2,400 ms** earlier WS bind + faster `--describe` (`<300ms` in `.venv`) | Low (preserve `__getattr__` lazy exports for backward compatibility) | `python -X importtime -m kryth.bridge --describe` |
| **3. Eliminate redundant `icacls.exe` spawns on `bridge.lock` / `bridge.discovery.json` & skip when ACL already hardened** | `_harden_private_permissions` spawns `icacls.exe` synchronously 4 times during startup (`data_root`, `bridge.lock`, `starting`, `ready`) | **50–300 ms** depending on Windows Defender | Low (keep first-time hardening on `data_root` dir, files inherit `(OI)(CI)F`) | `startup.log` `bridge_bound_ms` |
| **4. Parallelize frontend `useKrythLifecycle` verification checks** | `useKrythLifecycle.ts` awaits `bridgeStatus()`, then `getState()`, then `getConfig()` sequentially | **30–100 ms** faster transition from `VERIFYING` to `WORKSPACE_READY` | Low (read-only IPC/WS queries) | `performance.mark()` / `startup.log` |
| **5. Vite code-splitting / `React.lazy` for heavy deferred views** | `dist/assets/index-*.js` is `1,091.07 kB` (`318.74 kB` gzip) because `KrythSettingsView`, `KrythManagementViews`, `KrythRightPanel`, `mermaid`, `shiki`, `@pierre/diffs`, and `xterm` are in the initial entry graph | **30–50%** smaller initial JS parse/eval on WebView2 startup | Low (keep `KrythHomeScreen`, `KrythExecutionView` core, and `KrythComposer` eager) | `npm run build` chunk sizes + WebView2 first paint |
| **6. Reduce `sidecar/mod.rs` health poll interval (`100ms` -> `25ms` initial)** | `wait_for_health` sleeps `100 ms` per poll (`up to 100ms` wasted after bridge is already ready) | **~50 ms** average reduction | Negligible | `startup.log` `attempt` timing |

---

## 2. Architecture Constraints Respected

- **No fake readiness:** `KrythSplashScreen` and `useKrythLifecycle` continue to gate `WORKSPACE_READY` on real `bridgeStatus()`, `getState()`, and `getConfig()` verification.
- **No WebView2 shortcuts:** Primary app WebView2 and on-demand internal browser WebView2 remain separate; GPU acceleration is untouched; internal browser is already lazy (only created when user opens right panel or agent invokes browser tool).
- **Security preserved:** `data_root` retains user-only `(OI)(CI)F` ACL inheritance so `bridge.discovery.json` and `bridge.lock` remain private without spawning `icacls.exe` 4 times per boot.
