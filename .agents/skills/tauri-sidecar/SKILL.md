---
name: tauri-sidecar
description: Initialize and manage the Python KRYTH bridge as a Tauri 2 sidecar.
---

# Tauri 2 — Python Sidecar Management

This skill covers how to start, monitor, and shut down the KRYTH Python bridge as a Tauri 2 sidecar.

## Project Structure

```
apps/desktop/
├── src-tauri/
│   ├── Cargo.toml          # Rust dependencies
│   ├── tauri.conf.json     # Tauri configuration
│   ├── capabilities/       # Tauri permission allowlists
│   │   └── default.json
│   └── src/
│       ├── main.rs         # Tauri app entry
│       ├── lib.rs          # Command exports
│       └── sidecar/
│           └── mod.rs      # SidecarManager
├── src/                    # React frontend
└── package.json
```

## Cargo.toml Dependencies

```toml
[dependencies]
tauri = { version = "2", features = ["protocol-asset"] }
tauri-plugin-shell = "2"
serde = { version = "1", features = ["derive"] }
serde_json = "1"
tokio = { version = "1", features = ["full"] }
```

## tauri.conf.json Sidecar Config

```json
{
  "bundle": {
    "externalBin": ["binaries/kryth-bridge"]
  }
}
```

## Sidecar Manager (Rust)

```rust
// src-tauri/src/sidecar/mod.rs
use tauri::AppHandle;
use tauri_plugin_shell::ShellExt;

pub struct SidecarManager;

impl SidecarManager {
    pub async fn start(app: &AppHandle, cwd: &str, data_root: &str) -> Result<u32, String> {
        let sidecar = app.shell()
            .sidecar("kryth-bridge")
            .map_err(|e| e.to_string())?
            .args(["--ws", "--gui-launch", "--cwd", cwd, "--data-root", data_root]);

        let (_, child) = sidecar.spawn().map_err(|e| e.to_string())?;
        let pid = child.pid();

        // Poll health endpoint
        Self::wait_for_health(data_root).await?;

        Ok(pid)
    }

    async fn wait_for_health(data_root: &str) -> Result<(), String> {
        // Read discovery file, poll GET /health with token
        // Retry up to 10 times with 500ms delay
        todo!("implement health poll")
    }
}
```

## Discovery File Reading (Rust)

```rust
use std::path::PathBuf;
use serde::Deserialize;

#[derive(Deserialize)]
pub struct DiscoveryFile {
    pub port: u16,
    pub token: String,
    pub pid: u32,
    pub service_epoch: String,
    pub started_at: String,
    pub protocol: String,
}

pub fn discovery_path(data_root: &str) -> PathBuf {
    PathBuf::from(data_root).join("bridge.discovery.json")
}

pub fn read_discovery(data_root: &str) -> Result<DiscoveryFile, String> {
    let path = discovery_path(data_root);
    let content = std::fs::read_to_string(&path)
        .map_err(|e| format!("Cannot read discovery file: {}", e))?;
    serde_json::from_str(&content)
        .map_err(|e| format!("Cannot parse discovery file: {}", e))
}
```

## Tauri Commands

```rust
// src-tauri/src/lib.rs
#[tauri::command]
async fn start_bridge(app: AppHandle, cwd: String, data_root: String) -> Result<u32, String> {
    SidecarManager::start(&app, &cwd, &data_root).await
}

#[tauri::command]
async fn get_discovery(data_root: String) -> Result<DiscoveryFile, String> {
    read_discovery(&data_root)
}

#[tauri::command]
async fn stop_bridge(pid: u32) -> Result<(), String> {
    // SIGTERM → wait 5s → SIGKILL
    todo!()
}
```

## TypeScript Usage

```typescript
import { invoke } from '@tauri-apps/api/core';

const pid = await invoke<number>('start_bridge', { cwd, dataRoot });
const discovery = await invoke<DiscoveryFile>('get_discovery', { dataRoot });
```

## Current repository contract and security gaps

- Do not return the service token in a Tauri invoke result or event. `start_bridge` and `get_bridge_status` must return only the sanitized `BridgeInfo` DTO.
- Keep authentication in Rust. The desktop uses the Rust WebSocket transport and a Tauri `Channel` for events; commands cross typed `bridge_send` IPC. Never pass the token to renderer JavaScript or place it in a WebSocket URL.
- Use `tauri-plugin-shell` — do NOT use `std::process::Command` directly for the sidecar.
- `--data-root` is the exact directory containing `bridge.discovery.json` and `bridge.lock`; do not append a `kryth/desktop` suffix.
- Validate health against discovery PID, service epoch and protocol. HTTP 200 alone does not identify the intended sidecar.
- The sidecar binary packaging path is not configured. Add and verify Tauri `externalBin` for the target triple before claiming packaged startup works.
