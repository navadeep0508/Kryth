# KRYTH Native Windows ConPTY Implementation Report

## Scope

Replaced the primary Windows terminal transport with the Windows Pseudo Console
(ConPTY) API while preserving the existing Tauri IPC contract and React/xterm.js
terminal UI.

## Architecture

- `apps/desktop/src-tauri/src/terminal/mod.rs` owns terminal session state,
  ConPTY startup, output streaming, resize, and process cleanup.
- `apps/desktop/src-tauri/src/lib.rs` exposes `terminal_spawn`,
  `terminal_write`, `terminal_resize`, and `terminal_kill`.
- `apps/desktop/src/panels/TerminalPanel.tsx` creates xterm.js, forwards input,
  listens for `terminal:output`, and calls `terminal_resize` from `FitAddon`.

## IPC contract

| Command / event | Payload | Status |
| --- | --- | --- |
| `terminal_spawn` | `{ id, cwd, shell? }` | Preserved; `shell` is optional and defaults to PowerShell |
| `terminal_write` | `{ id, data }` | Preserved |
| `terminal_resize` | `{ id, cols, rows }` | Preserved and now registered |
| `terminal_kill` | `{ id }` | Preserved |
| `terminal:output` | `{ id, data }` | Preserved |
| `terminal:exit` | `{ id }` | Added |

## Implementation details

- Uses `windows` crate `0.62.2` for `CreatePseudoConsole`,
  `ResizePseudoConsole`, `ClosePseudoConsole`, `CreateProcessW`,
  `InitializeProcThreadAttributeList`, `UpdateProcThreadAttribute`, and
  `SetConsoleCtrlHandler`.
- Creates two inheritable anonymous pipes per session.
- Starts `powershell.exe -NoLogo` by default; `shell: "cmd"` starts `cmd.exe`.
- Sets `STARTF_USESTDHANDLES` with null standard handles. Without this, a child
  launched from a GUI host can inherit redirected stdio and see immediate EOF.
- Calls `SetConsoleCtrlHandler(None, false)` so ETX (`0x03`) written to the PTY
  input pipe is translated into `CTRL_C_EVENT` for the child instead of being
  consumed by the host.
- Streams output through a dedicated reader thread to `terminal:output`.
- Waits on the child process in a separate thread and emits `terminal:exit`.
- Calls `ResizePseudoConsole` for `terminal_resize`.
- Assigns each child to a Job Object with
  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
- `terminal_kill` terminates the process, closes the pseudoconsole, closes the
  job handle, and drops the input pipe.
- `TerminalManager::kill_all()` runs during application shutdown.
- `terminal_spawn` is idempotent by session id: reattaching the UI to an
  existing session does not spawn a duplicate shell.
- `TerminalPanel` no longer kills its session on every unmount. Tab switching
  preserves the shell; `handleCloseTerminalTab` explicitly kills the closed
  tab's session.

## Environment propagation

`build_environment_block` constructs a Unicode environment block for the child:

- Inherits the current process environment.
- Prepends runtime bin paths to `PATH`.
- Deduplicates `PATH` entries case-insensitively.
- Skips empty/malformed path entries.
- Applies runtime `env_vars` overrides.
- Sorts keys for a valid Windows environment block.
- Does not log environment values or credentials.

Automated test: `terminal::env_tests::environment_block_includes_unicode_and_dedupes_path`
covers Unicode values, PATH deduplication, and double-null termination.

## Automated verification

Executed on Windows:

- `cargo check` — passed.
- `cargo test --offline` — **42 passed, 0 failed**.
- `npm run type-check` — passed.
- `npm test` — **61 passed**.
- `npm run build` — passed.
- `npx tauri build --no-bundle` — release binary built at
  `apps/desktop/src-tauri/target/release/kryth-desktop.exe`.

## Actual Windows desktop verification

The real Tauri app was launched with WebView2 remote debugging enabled and
driven through the running React/xterm UI and Tauri IPC.

| Scenario | Result |
| --- | --- |
| PowerShell starts | Verified: prompt rendered in xterm.js |
| CMD starts with `shell: "cmd"` | Verified through the running app IPC; `CMD_OK` streamed |
| Interactive input | Verified: typed `echo XTERM_OK` through the xterm textarea and saw output |
| Continuous output | Verified: prompt and command output streamed into xterm.js |
| Ctrl+C interrupts a running command | Verified: `Start-Sleep -Seconds 30` was interrupted and the next command ran immediately |
| Resize updates ConPTY | Verified: resize to 100x25, then `[Console]::WindowWidth`/`Height` reported `100x25` |
| Multiple tabs | Verified: two tabs created two PowerShell processes; switching tabs preserved both PIDs |
| Closing one tab | Verified: closing `powershell #2` terminated only that shell; the other stayed alive |
| Shell exit reported | Verified: `terminal:exit` emitted with the correct session id |
| Closing KRYTH gracefully | Verified: `CloseMainWindow()` exited the app and left no `powershell.exe -NoLogo` process |
| Closing KRYTH forcefully | Verified: force-killing the app still left no shell processes (Job Object cleanup) |
| Orphaned processes | No orphaned shells observed after the scenarios above |
| Leaked handles | Not instrumented; no process/handle leak was observed via process checks |

## Known limitations

- The terminal UI only offers PowerShell tabs; CMD is supported by the backend
  `shell` argument but has no dedicated UI control.
- Handle counts were not measured with a handle-leak tool; cleanup is verified
  by process absence, not by handle counters.
- Switching tabs reattaches xterm to the existing shell, but output produced
  while the tab was unmounted is not replayed into the new xterm instance.
- Environment propagation is covered by a unit test; it was not separately
  asserted through a live shell prompt.
- Terminal scrollback/search and shell-profile selection remain out of scope.
