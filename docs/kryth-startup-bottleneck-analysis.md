# KRYTH Startup Bottleneck Analysis & Critical Path

## 1. Baseline Critical Path Timeline (Median `8,170 ms`)

```text
T0 (0ms)     kryth-desktop.exe launched
 │
 ├─ 0..404ms     Tauri setup + WebView2 environment creation
 ├─ 404..542ms   WebView2 HTML/1.09MB JS parse + React mount + useKrythLifecycle()
 │
 ├─ 542ms        invoke("start_bridge") -> SidecarManager::start()
 │   ├─ +2,801ms  PyInstaller --onefile unpack + kryth.bridge import -> config_loaded
 │   ├─ +3,161ms  server.start() + lock/ACL + WS bind -> bridge_bound
 │   └─ +1,714ms  KrythService.start() -> agent_open (465ms) -> /health ready
 │
 ├─ 8,167ms      start_bridge returns BridgeInfo
 └─ 8,170ms      bridge_connect established native WebSocket transport
```

## 2. Subsystem Classification

| Subsystem | Classification | Current Cost | Notes |
|---|---|---|---|
| Tauri `.setup()` + Main Window | **Critical Path** | `~404 ms` | Fast; can pre-spawn sidecar immediately here |
| Python Sidecar Unpack + `kryth.bridge` | **Critical Path** | `~5,962 ms` | Largest single share (73% of total boot) |
| `KrythService.start()` + `agent_open` | **Critical Path** | `~1,714 ms` | Needed before `session_ready` |
| `useKrythLifecycle` verification | **Critical Path** | Sequential | Can parallelize `bridgeStatus`/`getState`/`getConfig` |
| `AgentSession` warmup (MCP/plugins) | **Deferred (Stage B)** | `~7,514 ms` | Already runs asynchronously after `session_ready` |
| Internal WebView2 Browser | **On-Demand** | `0 ms` at boot | Only created when browser panel or browser tool opens |
| Settings / Management / Diff / Terminal / Mermaid | **On-Demand** | Bundled in `1.09 MB` chunk | Should be code-split via `React.lazy` |
