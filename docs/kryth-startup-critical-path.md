# KRYTH Startup Critical Path & Dependency Graph

## 1. Staged Startup Architecture

```text
Stage A (0 -> ~555 ms): Lightweight Shell + Splash
  T0 Process Launch
   └─> Rust AppState + init_startup_logging (~0 ms)
        └─> Tauri .setup() + WebView2 main window (432 ms median)
             └─> React mount + Branded Splash ("Establishing native connection", 555 ms median)
                  └─> useKrythLifecycle -> krythClient.connect() -> start_bridge

Stage B (~555 ms -> ~5,115 ms): Sidecar Ready + Critical Session Hydration
  start_bridge -> SidecarManager::start (spawns kryth-bridge.exe)
   ├─> [BOTTLENECK: PyInstaller --onefile 82.26 MB unpack: ~2,950 ms]
   ├─> config_loaded_ms (~94 ms) -> bridge_bound_ms (82.6 ms median)
   ├─> service_ready_ms (1,518.4 ms median: KrythService + Agent.open 449.6 ms)
   └─> bridge_connect WS (4,924 ms median) -> initialize() -> session_ready (4,929 ms median)
        ├─> useKrythLifecycle VERIFYING (bridgeStatus + getState + getConfig in parallel)
        └─> Stage B critical data: listSessions + providerList -> workspace_data_ready (5,053 ms)
             └─> workspace_ready / composer_interactive (5,115 ms median)

Stage C (Post-TTI +800 ms & On-Demand): Deferred & Optional Subsystems
  ├─> +800 ms idle: refreshCollections() (checkpoints, memories, MCP, skills)
  ├─> +2-8 s background: Python warmup_done_ms (provider/tool warmup)
  └─> On-demand only:
       ├─> Internal WebView2 Browser (KrythRightPanel + Edge runtime)
       ├─> ConPTY Terminal
       ├─> Monaco / Diff Viewer
       └─> KrythManagementViews (Settings, Automations, Skills/MCP, Memory) & KrythModals
```

## 2. Work Classification

| Work Item | Classification | Rationale |
|---|---|---|
| Tauri `.setup()` + main WebView2 creation | **Critical** | Required for first visible frame (`432–555 ms`). |
| `kryth-bridge` spawn + `server.start()` + `/health` | **Critical** | Backend intelligence & approval authority; workspace cannot accept tasks without it. |
| `initialize()` (`session_ready`) + `useKrythLifecycle` checks | **Critical** | Guarantees truthful readiness before enabling composer (`4,929–5,115 ms`). |
| `listSessions` + `providerList` | **Critical (Stage B)** | Needed for sidebar conversations and active model selector (`+124 ms`). |
| `listCheckpoints`, `listMemories`, `listMcp`, `listSkills` | **Deferred (+800 ms)** | Not needed for first prompt; deferred after `composer_interactive`. |
| `KrythManagementViews`, `KrythModals`, `KrythRightPanel` | **On-Demand (`React.lazy`)** | Loaded only when user opens Settings/Modals/Right Panel. |
| Internal WebView2 Edge runtime, ConPTY Terminal, `docx`, `tiktoken` | **On-Demand** | Zero startup cost until browser tool, terminal, `.docx`, or token-count path runs. |

## 3. Remaining #1 Critical-Path Bottleneck

After cutting `bridge_bound_ms` to `82.6 ms`, **`~58%` of the remaining `5,115 ms` TTI (`~2.95 s`) is PyInstaller `--onefile` self-extraction** of the `82.26 MB` sidecar binary on every launch. Switching the sidecar packaging format from `--onefile` to `--onedir` inside the NSIS installer is the single remaining change needed to bring warm/cold TTI under `3 seconds`.
