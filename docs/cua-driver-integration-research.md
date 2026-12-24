# CUA-Driver Integration Research

**Driver Version:** `cua-driver 0.85.0` (`x86_64-pc-windows-msvc`)  
**Binary Path:** `C:\Users\navadeep\AppData\Local\Programs\Cua\cua-driver\bin\cua-driver.exe`  
**Daemon Endpoint:** `\\.\pipe\cua-driver` (`status`: running, `permission mode: standard`)  
**UI Automation Backend:** Windows `CoCreateInstance(CUIAutomation)`

---

## 1. Available MCP Tools (`cua-driver`)

| Tool | Purpose | Key Parameters |
|---|---|---|
| `apps` | Enumerate visible windows/apps with PIDs, window IDs, and browser hints; select target PID or launch an app | `{}`, `{"select": <pid>}`, `{"launch": "<name>"}` |
| `computer` | Observe selected app (screenshot + UIA accessibility tree + single-use `view` ID) and execute up to 12 batched actions | `view`, `actions` (`click`, `double_click`, `right_click`, `type`, `set`, `insert`, `key`, `shortcut`, `hover`, `drag`, `scroll`, `expect`), `query`, `window`, `wait_for`, `wait_ms`, `image_only`, `max_width`, `format`, `quality`, `stop` |
| `browser` | Attach to CDP-enabled Chromium/Edge browser, inspect tabs/CSS controls, run JS `eval` or `cdp` commands | `query`, `image`, `tab`, `steps` (`eval`, `cdp`, `tab`) |
| `recording` | Record session actions to an output directory | `action`: `start_recording` \| `stop_recording` \| `get_recording_state`, `arguments` |

---

## 2. How `cua-driver` Achieves Input Isolation

1. **Process-Scoped Targeting (`apps({select: PID})`):** All `computer` observations and actions are bound to the selected application PID (`kryth-desktop.exe`) and its window IDs.
2. **Background Delivery & Virtual Cursor Overlay (`Cua.AgentCursorOverlay.default`):** `cua-driver` runs with background delivery enabled by default (not `--foreground`), rendering an independent agent cursor overlay without moving the user's physical mouse or stealing unrelated windows.
3. **UI Automation First (`CUIAutomation`):** Controls are addressed by single-use accessibility `row` indices or exact `name` strings (with `point: [x, y]` fallback in returned image coordinates). Text replacement (`set`) and clicks (`click` / UIA `invoke`) operate through UIA/background window messaging rather than global OS mouse/keyboard hijacking.
4. **Native WebView2 Limitation:** Tauri 2 on Windows hosts both the React shell and the embedded browser in Microsoft Edge WebView2 (`RootWebArea`). When WebView2 exposes multiple `RootWebArea` documents, `computer` returns UIA elements from the focused/primary `RootWebArea` first and may require `query` filtering or coordinate-based `point` clicks/scrolls if a control is inside an unindexed sub-webview.
5. **No-Hijack Guardrails:** Never pass `--foreground` or target non-KRYTH PIDs (`explorer.exe`, `WindowsTerminal.exe`, `msedge.exe`, `Antigravity.exe`) during KRYTH testing.

---

## 3. Recommended Testing Approach for KRYTH Desktop

1. **Attach:** Run `apps({})`, locate `kryth-desktop.exe`, call `apps({"select": <pid>})`.
2. **Observe & Filter:** Call `computer({})` to get window bounds, `view` ID, and screenshot. Use `computer({"query": "label1|label2"})` to locate specific React controls when the embedded browser WebView2 tree dominates the top 68 rows.
3. **Interact Safely:** Use `row` / `name` for UIA-exposed controls and verified `[x, y]` coordinates from the current `view` screenshot when targeting custom-styled React elements inside Tauri WebView2. Always pass `view: <current_view_id>` and inspect the returned screenshot after each batch.
4. **Evidence Capture:** Copy/save offloaded PNG screenshots from each step into `artifacts/cua-driver/<phase>/` for visual audit and regression evidence.
