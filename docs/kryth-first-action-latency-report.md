# KRYTH First-Action Latency Report

## 1. Test Setup

- **Executable:** Rebuilt release `apps/desktop/src-tauri/target/release/kryth-desktop.exe`
- **Automation:** `cua-driver 0.85.0` isolated background UIA interaction
- **Trace ID:** `7dc868ec5b72` (logged in `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log`)
- **Provider / Model:** NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`)
- **Prompt:** `"List the files in the current workspace directory and reply in one sentence."`

## 2. Measured First-Action Timeline

| Milestone | Monotonic `elapsed_ms` from `T0` | Delta from `first_submit` | Category |
|---|---:|---:|---|
| `workspace_ready` / `composer_interactive` | 6,226 ms | — | App startup (CUA-launched run) |
| `first_submit` | 24,942 ms | **0 ms** | User/CUA submits prompt |
| `agent_start` | 25,741 ms | **+799 ms** | Local UI -> WS -> Python agent dispatch |
| Provider HTTP 1st `200 OK` | ~26,910 ms | +1,968 ms | Remote LLM API latency (`+1,169 ms` from `agent_start`) |
| `first_tool` (`list_directories`) | 30,892 ms | **+5,950 ms** | LLM tool call emitted; `list_dir .` executed in **`7 ms`** |
| `first_token` (final streamed text) | 32,406 ms | **+7,464 ms** | First visible answer token after tool result |
| `agent_done` | 35,227 ms | **+10,285 ms** | Task completed (`28,133 tokens`) |

## 3. Latency Separation (Local Application vs. Network/Model)

- **Local KRYTH Dispatch Overhead (`first_submit -> agent_start`):** **`799 ms`** (includes Zustand store update, IPC `bridge_send`, WebSocket frame, and Python session prompt setup).
- **Local Tool Execution (`list_directories`):** **`7 ms`** (shown directly in the UI activity pill `List dir . 7ms Completed`).
- **Model / Network Inference Latency:** **`~9.48 s`** (`92.2%` of total first-action duration — two `HTTP 200` roundtrips to `integrate.api.nvidia.com`).

## 4. Defect Caught & Fixed During First-Action Testing

- The initial Phase 2 CUA test caught `NameError: name 'tiktoken' is not defined` inside `estimate_request_size()` in [utils/text.py](file:///c:/Users/navadeep/Documents/projects/kryth/utils/text.py) when sending the first prompt.
- Fixed by adding lazy `import tiktoken` inside `estimate_request_size()`, rebuilt the sidecar and release `kryth-desktop.exe`, and re-verified the full tool-using task to `Task completed` with zero errors.
