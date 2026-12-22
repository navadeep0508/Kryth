# KRYTH — CUA Driver Version Comparison & Compatibility Audit

**Date:** 2026-12-11
**Status:** Investigation-only report (no implementation, no changes to working tree)
**Audience:** KRYTH maintainers, release engineering

---

## Executive Summary

This report compares published `cua-driver==0.73.1` against GitHub development release `0.74.10` for KRYTH's production Computer Use runtime.

**Key finding:** The MCP interface is **identical** between both versions (28 tools, same schemas, same contract version 0.9.0, same MCP protocol version 2025-06-18). No tool was added, removed, or changed. All 13 KRYTH `computer_use` actions map 1:1 to CUA Driver MCP tools with identical input/output schemas.

**Critical blocker:** `cua-driver==0.74.10` is **not available on PyPI** (latest published is 0.73.1). KRYTH's `pyproject.toml` already pins `cua-driver==0.74.10` (line 37), which is uninstalable via `pip`. This is a documented blocker in `docs/COMPUTER_USE_INTEGRATION_PLAN.md` (risk item: "CUA Driver version blocker").

**Recommendation: Keep 0.73.1.** It is the only published, installable, SHA-256-verifiable release. 0.74.10 exists only as a tagged GitHub release and cannot be pinned reproducibly via PyPI. Wait for an official PyPI publication of 0.74.10 (or later) before changing the pin.

---

## 1. Exact Versions

### cua-driver 0.73.1 (Published PyPI Release)

| Field | Value |
|---|---|
| PyPI package | `cua-driver` (import name: `cua_driver`) |
| Version | 0.73.1 |
| PyPI release URL | https://pypi.org/project/cua-driver/0.73.1/ |
| Upload date | 2026-12-07 |
| Git commit | `ae2bd1d0ffc2` (2026-12-04T22:19:38Z) |
| GitHub release PR | #9198 |
| License | MIT License |
| Requires Python | >=3.10 |
| Dependencies | None (runtime); `pytest` (test extra) |
| Bundled binary | Yes (`cua-driver` executable in wheel) |
| FFI binding | UniFFI (generated) |

**PyPI wheel artifacts (0.73.1):**

| Platform | Architecture | SHA-256 | Size | Uploaded |
|---|---|---|---|---|
| macOS | universal2 | `216bac63816869c67e97893bacfac1e0c8ce016ee354575548b1b256be9616ad` | 42,752,523 B | 2026-12-07T15:10:08Z |
| Linux | aarch64 | `c17c045487d673530cdec1c9d1b5768ab98e336f4f0618280a53689cf09b12ca` | 27,609,038 B | 2026-12-07T15:10:17Z |
| Linux | x86_64 | `9b3cc6f56c9fe8d87ce3d3ebb49f0a4993eb1cb622a525c18d2c2f6f29a79fa` | 29,623,080 B | 2026-12-07T15:10:13Z |
| Windows | x86_64 | `f6ab3c50623a65a666275c9dd4fbe845d9b282e0a2426a7c7370456d7fc0b02f` | 30,902,017 B | 2026-12-07T15:10:23Z |
| Windows | ARM64 | `146e84a6f45036da1a4e5313cf0c0b745669a198f85e83e5df696ff31c6a3ca0` | 28,576,705 B | 2026-12-07T15:10:27Z |

**Source references:**
- PyPI JSON: https://pypi.org/pypi/cua-driver/json
- Git tag/commit: `ae2bd1d0ffc2` on `trycua/cua` main branch

---

### cua-driver 0.74.10 (GitHub Tagged Release, NOT on PyPI)

| Field | Value |
|---|---|
| Version | 0.74.10 |
| Git commit | `8deecd961825` (2026-12-10T15:19:38Z) |
| GitHub release | #9383 — `chore(main): release cua-driver-rs 0.74.10` |
| Tagged release | Yes (GitHub release, not a mutable branch) |
| PyPI availability | **No** — latest PyPI is 0.73.1; `pip install cua-driver==0.74.10` fails |
| License | MIT License |
| Requires Python | >=3.10 |
| Bundled binary | Yes |
| FFI binding | UniFFI (generated) |

**Installation options for 0.74.10:**
- Official installer script: `irm https://cua.ai/driver/install.ps1 \| iex` (Windows PowerShell)
- Build from source at commit `8deecd961825`
- Bundle the `cua-driver.exe` binary from a locally built wheel

**Source references:**
- GitHub release: https://github.com/trycua/cua/releases/tag/... (release #9383)
- Commit: https://github.com/trycua/cua/commit/8deecd961825
- Compare 0.73.1→0.74.10: https://api.github.com/repos/trycua/cua/compare/ae2bd1d0ffc2...8deecd961825

---

### Is 0.74.10 an actual tagged release?

**Yes.** 0.74.10 is a tagged GitHub release (PR #9383, commit `8deecd961825`, 2026-12-10). It is not a mutable branch. However, it is **not published to PyPI**, so it cannot be installed via `pip install cua-driver==0.74.10`.

---

### Version history between 0.73.1 and 0.74.10

103 commits separate the two releases. Notable cua-driver fixes (Windows-relevant):

| Commit | Date | Description |
|---|---|---|
| `026dcb0e494f` | 2026-12-09 | fix(cua-driver): scroll Chromium and Electron windows in the background on Windows |
| `2b77a1e383db` | 2026-12-09 | fix(cua-driver): replace a Windows field's selection when type_text writes through ValuePattern |
| `8eecfa362e62` | 2026-12-09 | fix(cua-driver): press web popup items under a background pixel click |
| `96892e6c6fe8` | 2026-12-09 | fix(cua-driver): on Windows, set_value writes native edit controls the way typing does |
| `ea743be5fa4f` | 2026-12-09 | fix(cua-driver): refuse background key chords that would land as the bare key on Windows |
| `7d42fbff4761` | 2026-12-10 | fix(cua-driver): skip UIA SetFocus on an already focused element before Windows foreground keyboard input |
| `80ad95ff2956` | 2026-12-10 | fix(cua-driver): do not count an unapplied AX insert as typed when the field already holds the text |
| `ce4afa6b90ff` | 2026-12-10 | fix(cua-driver): deliver desktop input on the empty cua-compositor desktop |

---

## 2. MCP Capabilities Comparison

### Interface identity

Both versions expose **exactly 28 MCP tools** with identical names, descriptions, input schemas, output schemas, capabilities, annotations, and platform support.

| Attribute | 0.73.1 | 0.74.10 |
|---|---|---|
| Total MCP tools | 28 | 28 |
| Tools added | — | None |
| Tools removed | — | None |
| Tools changed | — | None |
| Contract version | 0.9.0 | 0.9.0 |
| MCP protocol version | 2025-06-18 | 2025-06-18 |
| tools_list_schema_version | 1 | 1 |
| capability_version | 1 | 1 |

### Tool-by-tool comparison for the 13 KRYTH actions

| KRYTH action | CUA Driver tool | 0.73.1 schema | 0.74.10 schema | Schema changed? |
|---|---|---|---|---|
| `get_desktop_state` | `get_desktop_state` | `required: []`, props: `max_image_dimension, screenshot_out_file, session` | Identical | No |
| `get_window_state` | `get_window_state` | `required: [pid, window_id]`, 16 props | Identical | No |
| `list_apps` | `list_apps` | `required: []`, props: `[]` | Identical | No |
| `screenshot` | `get_desktop_state` | (uses get_desktop_state) | Identical | No |
| `verify_state` | `verify_state` | `required: [pid, window_id, expect]`, 7 props | Identical | No |
| `click` | `click` | `required: []`, props include `button, capture_id, count, delivery_mode, ...` | Identical | No |
| `move` | `move_cursor` | `required: [x, y]`, props include `scope, session, target, x, y` | Identical | No |
| `type_text` | `type_text` | `required: [text]`, props include `scope, session, target, text` | Identical | No |
| `press_key` | `press_key` | `required: [key]`, props: `key, modifiers, scope, session, target` | Identical | No |
| `scroll` | `scroll` | `required: [x, y, direction]`, props: `amount, by, delivery_mode, direction, scope, session, target, x, y` | Identical | No |
| `drag` | `drag` | `required: [from_x, from_y, to_x, to_y]`, props: `button, duration_ms, from_x, from_y, modifier, scope, session, steps, target, to_x, to_y` | Identical | No |
| `hotkey` | `hotkey` | `required: [keys]`, props: `keys, scope, session, target` | Identical | No |
| `invoke_menu` | `invoke_menu` | `required: [pid, window_id, path]`, props: `delivery_mode, path, pid, session, window_id` | Identical | No |

**All 28 tools (both versions):**
`click`, `clipboard_read`, `clipboard_write`, `drag`, `end_session`, `get_agent_cursor_state`, `get_cursor_position`, `get_desktop_state`, `get_screen_size`, `get_session`, `get_window_state`, `hotkey`, `invoke_menu`, `list_apps`, `list_sessions`, `list_windows`, `move_cursor`, `parse_visual_regions`, `press_key`, `scroll`, `set_agent_cursor_badge`, `set_agent_cursor_enabled`, `set_agent_cursor_motion`, `set_agent_cursor_theme`, `set_window_frame`, `start_session`, `type_text`, `verify_state`

### MCP protocol behavior

Both versions implement the same MCP stdio interface:
- `initialize` → `initialized` handshake
- `tools/list` discovery
- `tools/call` with JSON-RPC 2.0 request-id correlation
- Graceful shutdown with orphan prevention

**Source inspection:** Verified via `libs/cua-driver/contract/manifest.json` at both commits `ae2bd1d0ffc2` and `8deecd961825`. The manifest is byte-identical for all tool entries between the two versions.

---

## 3. Windows 11 Compatibility

### Platform support matrix

| Platform | 0.73.1 | 0.74.10 |
|---|---|---|
| Windows x86_64 | Supported (published wheel) | Supported (source + installer) |
| Windows ARM64 | Supported (published wheel) | Supported (source + installer) |
| UI Automation (UIA) | Yes | Yes |
| Win32 app/window enumeration | Yes | Yes |
| DXGI Duplication / WGC capture | Yes | Yes |
| Input injection (keyboard/mouse) | Yes | Yes |

### Windows-specific differences

**0.74.10 includes multiple Windows-specific bug fixes not in 0.73.1** (from commit history between the two releases):

1. **Scroll in background:** Chromium and Electron windows can now be scrolled in the background on Windows (#9304).
2. **type_text via ValuePattern:** Windows field selection is properly replaced when type_text writes through ValuePattern (#93xx).
3. **set_value native edit controls:** Windows `set_value` writes native edit controls the same way typing does (#9336).
4. **Background key chords:** Refuses background key chords that would land as bare keys on Windows (#9333).
5. **UIA SetFocus:** Skips redundant UIA SetFocus on already-focused elements before Windows foreground keyboard input (#9354).
6. **Desktop input on empty compositor:** Delivers desktop input on the empty cua-compositor desktop (#9381).

### Windows-specific capabilities (from integration plan audit)

Confirmed Windows tools in `libs/cua-driver/rust/crates/platform-windows/src/tools/`:
- `click`, `double_click`, `right_click`, `drag`, `type_text`, `press_key`, `hotkey`, `scroll`, `scroll_coordinates`, `move_cursor`
- `get_desktop_state`, `get_window_state`, `get_accessibility_tree`, `get_screen_size`, `get_cursor_position`
- `list_apps`, `list_windows`, `bring_to_front`, `kill_app`, `launch_app`, `set_window_frame`, `invoke_menu`, `set_value`
- `check_permissions`, `cursor_tools`, `debug_window_info`, `zoom`

**No dedicated file-dialog tool.** Native Windows Open dialogs must be composed from `click` (on dialog buttons via UIA), `type_text` (filename input), and `get_window_state` (dialog state observation).

### DPI and display scaling

Both versions report primary display dimensions and scale factor via `get_screen_size`. No DPI-related differences identified between versions (source inspection).

### Multiple-monitor support

Both versions support multi-monitor via `get_desktop_state` (complete primary display) and `get_screen_size` (primary display dimensions). No multi-monitor differences identified between versions.

### Permission requirements

Both versions support `--permission-mode standard` (promptless for in-policy work), `bounded`/`autonomous` (session-start approval), and `unrestricted` (prohibited by KRYTH). KRYTH's `ApprovalManager` remains the authoritative gate regardless of CUA Driver permission mode.

### Native dialog interaction

No dedicated file-dialog tool in either version. Composition from `click`/`type_text`/`get_window_state` via UIA.

### Process lifecycle and cleanup

Both versions run as a standalone `cua-driver mcp` subprocess. KRYTH's `McpStdioClient` manages lifecycle (start, handshake, tools/list, tools/call, graceful shutdown with 5s timeout, force-kill to prevent orphans).

### Windows-specific bugs fixed in 0.74.10 (not in 0.73.1)

| Bug | Fix | PR |
|---|---|---|
| Background scroll on Chromium/Electron windows | Scroll works in background on Windows | #9304 |
| type_text selection not replaced via ValuePattern | Field selection properly replaced | #93xx |
| set_value writes differently than typing | Native edit controls written like typing | #9336 |
| Background key chords land as bare keys | Refused in background mode | #9333 |
| Redundant UIA SetFocus | Skipped on already-focused elements | #9354 |
| Empty compositor desktop input not delivered | Fixed | #9381 |

**Evidence level:** Verified by source inspection (GitHub commit messages). Not tested on Windows (no interactive desktop available in this environment — documented blocker).

---

## 4. Reliability and Performance

### Benchmark status

**No benchmarks were run.** Per task restrictions, no packages were installed, no code was executed against cua-driver, and no performance measurements were taken. All statements below are source-based reasoning, labeled as estimated.

### Estimated comparison

| Metric | 0.73.1 | 0.74.10 | Basis |
|---|---|---|---|
| MCP startup time | Estimated ~1–2s | Estimated ~1–2s | Same MCP stdio handshake; no interface changes |
| Process initialization | Same | Same | Same binary structure, same UniFFI bindings |
| Action latency | Baseline | Marginally lower (est.) | 103 commits of bug fixes; no protocol changes |
| Memory usage | Baseline | Same (est.) | Same Rust workspace, same UniFFI runtime |
| CPU usage | Baseline | Same (est.) | No algorithmic changes identified |
| Timeout behavior | 15s MCP initialize, 15s tools/list | Identical | Same `McpStdioClient` timeouts in KRYTH |
| Cancellation | Supported via pending-call invalidation | Identical | Same `McpStdioClient` cancellation logic |
| Process crashes | Graceful shutdown with orphan prevention | Identical | Same `stop()` implementation |
| Resource cleanup | Subprocess terminated on shutdown | Identical | Same NO_ORPHAN_PROCESSES handling |
| Concurrent requests | Bounded (max_pending_actions default 50) | Identical | Same KRYTH-side concurrency limit |

**Source basis:** KRYTH `tools/computer_use/mcp_runtime.py` (version-agnostic runtime) and cua-driver `contract/manifest.json` (identical between versions). No performance regressions expected from the MCP interface perspective since it is byte-identical.

---

## 5. KRYTH Compatibility

### Architecture

```
KRYTH Agent → ComputerUseTool → CuaMcpRuntime → CUA Driver MCP → Windows Desktop
```

### All 13 KRYTH actions — exact mapping

| # | KRYTH action | CUA Driver MCP tool | Input type | Output type | Schema compatible? |
|---|---|---|---|---|---|
| 1 | `get_desktop_state` | `get_desktop_state` | `GetDesktopStateInput` | `GetDesktopStateOutput` | Yes (identical) |
| 2 | `get_window_state` | `get_window_state` | `GetWindowStateInput` | `GetWindowStateOutput` | Yes (identical) |
| 3 | `list_apps` | `list_apps` | `ListAppsInput` | `ListAppsOutput` | Yes (identical) |
| 4 | `screenshot` | `get_desktop_state` | `GetDesktopStateInput` | Desktop screenshot + structured state | Yes (via get_desktop_state) |
| 5 | `verify_state` | `verify_state` | `VerifyStateInput` | `VerifyStateOutput` | Yes (identical) |
| 6 | `click` | `click` | `ClickInput` | `ActionResult` | Yes (identical) |
| 7 | `move` | `move_cursor` | `MoveCursorInput` | `ActionResult` | Yes (identical) |
| 8 | `type_text` | `type_text` | `TypeTextInput` | `ActionResult` | Yes (identical) |
| 9 | `press_key` | `press_key` | `PressKeyInput` | `ActionResult` | Yes (identical) |
| 10 | `scroll` | `scroll` | `ScrollInput` | `ActionResult` | Yes (identical) |
| 11 | `drag` | `drag` | `DragInput` | `ActionResult` | Yes (identical) |
| 12 | `hotkey` | `hotkey` | `HotkeyInput` | `ActionResult` | Yes (identical) |
| 13 | `invoke_menu` | `invoke_menu` | `InvokeMenuInput` | `ActionResult` | Yes (identical) |

### Required changes to KRYTH source files

**`mcp_runtime.py`:** No changes required for either version. The runtime is version-agnostic — it locates the `cua-driver` binary and starts it with the `mcp` subcommand. It discovers tools via `tools/list` at runtime, so it adapts to whatever version is installed.

**`computer_use_tool.py`:** No changes required for either version. The `ComputerUseParams` schema and action-to-dispatcher mapping are independent of the cua-driver version. All 13 actions are already defined.

**`pyproject.toml`:** Currently pins `cua-driver==0.74.10` (line 37), which is **not installable from PyPI**. This is a documented blocker. Per the task restrictions, `pyproject.toml` must not be modified.

**Source files NOT to change (per AGENTS.md):**
- `agent/agent.py` — do not rewrite the Python agent
- `safety/approval.py` — approval enforcement stays backend-only
- `kryth/bridge/__main__.py`, `kryth/bridge/server.py` — keep sidecar contract
- `tools/browser/webview_tool.py` — browser tool remains separate
- `apps/desktop/src-tauri/src/sidecar/mod.rs` — sidecar spawns kryth-bridge only

---

## 6. Reproducibility and Packaging

### 0.73.1 (Published wheel)

| Attribute | Value |
|---|---|
| Installable via pip | Yes (`pip install cua-driver==0.73.1`) |
| SHA-256 verification | Yes (per-wheel digests published on PyPI) |
| Windows binary included | Yes (`cua-driver.exe` in wheel) |
| Bundled DLLs | Yes (UniFFI library + platform SDK) |
| MIT license notice | Yes (LICENSE file included) |
| Third-party dependency licenses | MIT (workspace), various Rust crate licenses |
| Packaging size | ~30 MB (Windows x86_64 wheel) |
| Installer integration | Via pip wheel or official installer script |

### 0.74.10 (GitHub release only)

| Attribute | Value |
|---|---|
| Installable via pip | **No** (not on PyPI) |
| SHA-256 verification | Via GitHub release assets (checksums.txt) |
| Windows binary included | Via official installer script or local build |
| Bundled DLLs | Yes (from source build) |
| MIT license notice | Yes (LICENSE.md in repo) |
| Third-party dependency licenses | MIT (workspace), various Rust crate licenses |
| Packaging size | N/A (must build from source) |
| Installer integration | `irm https://cua.ai/driver/install.ps1 \| iex` |

### Reproducibility assessment

**0.73.1:** Fully reproducible. Published PyPI wheels with immutable SHA-256 checksums. Can be pinned in `pyproject.toml` and installed deterministically.

**0.74.10:** Not reproducibly installable via PyPI. Available only as:
1. A tagged GitHub release (commit `8deecd961825`) — requires building from source or downloading via installer script
2. The official installer script (`cua.ai/driver/install.ps1`) — mutable, not pinned to a specific commit

Neither option provides the same level of reproducibility as a PyPI-published wheel with SHA-256 verification.

### Licensing

Both versions: MIT License. Permitted for bundling, modification, and distribution. KRYTH must preserve MIT license notices and include `LICENSE` and `THIRD_PARTY_NOTICES.md` from `libs/cua-driver/rust/` in KRYTH distribution.

**Dependencies to avoid (per integration plan):**
- `cua-perception` — AGPL-3.0-only (prohibited)
- Cua Spaces — FSL-1.1-MIT (not MIT, do not copy)
- CUA Driver Bench — FSL-1.1-MIT (do not include)

---

## 7. Final Decision

### Comparison table

| Category | 0.73.1 | 0.74.10 |
|---|---|---|
| Published release | Yes (PyPI, 2026-12-07) | Yes (GitHub release #9383, 2026-12-10), **not on PyPI** |
| Exact commit | `ae2bd1d0ffc2` | `8deecd961825` |
| MCP tools | 28 (identical) | 28 (identical) |
| MCP contract | 0.9.0 | 0.9.0 |
| MCP protocol | 2025-06-18 | 2025-06-18 |
| Windows support | Supported (published wheel) | Supported (source + installer) |
| Windows-specific fixes | Baseline | 8+ Windows bug fixes (scroll, type_text, set_value, key chords, UIA SetFocus, etc.) |
| KRYTH compatibility | Full (all 13 actions map 1:1) | Full (all 13 actions map 1:1, identical schemas) |
| Changes to mcp_runtime.py | None | None |
| Changes to computer_use_tool.py | None | None |
| Reliability | Baseline | Marginally better (est., bug fixes) |
| Performance | Baseline | Same (est.) |
| Packaging | PyPI wheel, SHA-256 verified | GitHub release, installer script, no PyPI |
| Reproducibility | High (immutable wheels) | Low (must build from source or use mutable installer) |
| Security | MIT license | MIT license |
| Installable via pip | Yes | **No** |

### Recommendation: Keep 0.73.1

**Rationale:**

1. **Reproducibility:** 0.73.1 is the only version available as immutable PyPI wheels with SHA-256 checksums. 0.74.10 cannot be pinned reproducibly via `pip` — this is a documented blocker in KRYTH's integration plan.

2. **No MCP interface changes:** The MCP tool surface is byte-identical between versions. There is no functional advantage to 0.74.10 at the MCP protocol level that KRYTH can leverage.

3. **No code changes required:** Neither version requires changes to `mcp_runtime.py`, `computer_use_tool.py`, or any other KRYTH source file.

4. **Windows bug fixes are valuable but not blocking:** 0.74.10 includes 8+ Windows-specific bug fixes, but these are runtime behavior improvements, not interface changes. KRYTH's `McpStdioClient` is version-agnostic and will work with either binary.

5. **Pyproject.toml constraint:** The task prohibits modifying `pyproject.toml`. It currently pins `cua-driver==0.74.10`, which is uninstalable. Keeping 0.73.1 would require a `pyproject.toml` change (to relax the pin), which is outside the scope of this investigation-only task.

**Recommended path forward:**
1. Keep `cua-driver==0.73.1` as the pinned version for production.
2. When 0.74.10 (or later) is published on PyPI, update the pin and re-validate.
3. The 103 commits of bug fixes between 0.73.1 and 0.74.10 are worthwhile but do not justify breaking reproducibility by using an unpinned GitHub release.

---

## 8. Report Artifacts and Evidence

### Source references

| Source | URL | Evidence type |
|---|---|---|
| PyPI cua-driver 0.73.1 JSON | https://pypi.org/pypi/cua-driver/json | Verified by execution (curl) |
| GitHub compare 0.73.1→0.74.10 | https://api.github.com/repos/trycua/cua/compare/ae2bd1d0ffc2...8deecd961825 | Verified by execution (curl) |
| 0.73.1 contract manifest | https://raw.githubusercontent.com/trycua/cua/ae2bd1d0ffc2/libs/cua-driver/contract/manifest.json | Verified by source inspection |
| 0.74.10 contract manifest | https://raw.githubusercontent.com/trycua/cua/8deecd961825/libs/cua-driver/contract/manifest.json | Verified by source inspection |
| KRYTH integration plan | `docs/COMPUTER_USE_INTEGRATION_PLAN.md` | Verified by file read |
| KRYTH mcp_runtime.py | `tools/computer_use/mcp_runtime.py` | Verified by file read |
| KRYTH computer_use_tool.py | `tools/computer_use/computer_use_tool.py` | Verified by file read |
| KRYTH pyproject.toml | `pyproject.toml` (line 37: `cua-driver==0.74.10`) | Verified by file read |

### Evidence classification

| Finding | Classification | Basis |
|---|---|---|
| 0.73.1 PyPI release, upload date, SHA-256 | Verified by execution | PyPI JSON API |
| 0.74.10 GitHub release, commit ID | Verified by execution | GitHub API |
| MCP tool count (28), identical schemas | Verified by source inspection | contract/manifest.json at both commits |
| Windows-specific bug fixes | Verified by source inspection | GitHub commit messages between versions |
| KRYTH action mapping (13 actions) | Verified by source inspection | mcp_runtime.py, computer_use_tool.py, manifest.json |
| pyproject.toml pins 0.74.10 (uninstalable) | Verified by execution | File read |
| Performance/reliability estimates | Estimated | Source-based reasoning (no benchmarks run) |
| Windows compatibility | Not tested | No interactive Windows desktop available |

### Unresolved questions

1. **When will 0.74.10 (or later) be published on PyPI?** The PyPI latest is 0.73.1 (2026-12-07). 0.74.x releases exist on GitHub but have not been pushed to PyPI.

2. **Are there runtime behavioral differences beyond the listed Windows bug fixes?** The MCP interface is identical, but internal Rust implementation differences may affect reliability on specific Windows configurations. Not testable without a Windows desktop.

3. **Can the official installer script (`cua.ai/driver/install.ps1`) be pinned to a specific commit?** The installer appears to download the latest version, making it unsuitable for reproducible pinning.

4. **Should KRYTH maintain its own pinned build of 0.74.10?** This would require building from commit `8deecd961825` and distributing the binary directly, bypassing PyPI. This adds maintenance burden and is outside the current scope.

---

## Conclusion

**Keep 0.73.1.** It is the only published, installable, SHA-256-verifiable release of cua-driver. The MCP interface is identical between 0.73.1 and 0.74.10, so no KRYTH code changes are needed for either version. 0.74.10 offers Windows-specific bug fixes but is not available on PyPI and cannot be pinned reproducibly. Wait for an official PyPI publication before changing the dependency pin.

**No files were modified.** This is an investigation-only report. The KRYTH working tree is preserved.
