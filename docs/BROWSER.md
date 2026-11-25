# KRYTH Browser Integration

KRYTH integrates **KRYTH Browser** (`bsk`), a separate open-source local browser automation MCP server maintained at:

- Repository: https://github.com/navadeep0508/KRYTH-Browser
- Releases: https://github.com/navadeep0508/KRYTH-Browser/releases

KRYTH Browser runs alongside KRYTH's existing KUBA implementation without replacing or removing KUBA.

---

## Architecture

- **`tools/browser/installer.py` (`BrowserInstaller`)**: Handles OS/architecture detection, release manifest retrieval (`version.json`), SHA-256 checksum verification, safe archive extraction (blocking path traversal and symlinks), and atomic installation into a user-writable managed directory.
- **`tools/browser/manager.py` (`BrowserManager`)**: Manages installation state, `bsk doctor` extension readiness diagnostics, daemon reuse/startup, stdio MCP connection through KRYTH's existing `MCPManager`, dynamic tool discovery & registration into `ToolRegistry` under `browser.*`, health checks, and clean shutdown.
- **`tools/browser/setup_tool.py` (`BrowserSetupTool`)**: Registers the built-in `browser_setup` tool so the agent can activate browser capabilities on demand during a task without manual MCP configuration.

---

## Automatic Installation

When a browser task is requested and `bsk` is not yet installed:

1. KRYTH detects the host platform (`windows-x64`, `linux-x64`, `linux-arm64`, `darwin-x64`, `darwin-arm64`).
2. Fetches the official release manifest (`https://github.com/navadeep0508/KRYTH-Browser/releases/latest/download/version.json`).
3. Streams the platform archive to a temporary file, verifies its SHA-256 digest before extracting, and verifies `bsk --version`.
4. Installs into the managed directory without requiring administrator privileges:
   - **Windows**: `%LOCALAPPDATA%\KRYTH\browser\`
   - **macOS**: `~/Library/Application Support/KRYTH/browser/`
   - **Linux**: `~/.local/share/kryth/browser/`

If an update fails, KRYTH preserves the existing working binary.

---

## First-Time Browser Extension Setup

KRYTH Browser communicates with Chrome or Edge through its browser extension.

`BrowserManager.check_extension()` runs `bsk doctor` and distinguishes:

- `ready`: Extension connected and paired.
- `not_installed`: Extension not installed.
- `disabled`: Extension installed but disabled.
- `not_paired`: Extension installed but not paired with the local daemon.
- `browser_not_running`: Chrome or Edge is not running.
- `daemon_unavailable`: Local daemon is unreachable.

If setup is required, KRYTH downloads and SHA-256 verifies the official extension archive into `<managed_dir>/extension` and provides step-by-step instructions to load it via `chrome://extensions` or `edge://extensions` (Developer mode -> Load unpacked) and pair it.

---

## MCP Integration & Dynamic Tool Registration

- `BrowserManager.connect_mcp()` launches `bsk mcp` over stdio using KRYTH's existing `MCPManager` and `MCPClient` (`fastmcp.Client` + `StdioTransport`).
- Tools returned by `tools/list` are dynamically registered into `ToolRegistry` under the `browser.` namespace (e.g., `browser.bsk_session`, `browser.bsk_page`, `browser.bsk_inspect`, `browser.bsk_interact`, `browser.bsk_tabs`, etc.).
- Because `Agent._agentic_loop()` refreshes `tool_registry.get_schemas()` on every turn, newly registered `browser.*` tools become available to the model immediately in the same task.

---

## Configuration

Optional settings under `[browser]` in `config.toml`:

```toml
[browser]
enabled = true
preferred_browser = "auto" # "auto", "chrome", or "edge"
auto_update = false
connection_timeout = 30.0
debug = false
```

---

## Security & Ownership Model

- All `browser.*` tools are registered as `ToolKind.MCP` and remain subject to KRYTH's `ApprovalManager` (`PLAN` mode rejects mutations; `ON_REQUEST` / `MANUAL` require confirmation).
- Server-side human/agent ownership (`AGENT_OWNED -> WAITING_FOR_HUMAN -> HUMAN_OWNED -> REACQUIRING -> AGENT_RESUMED -> AGENT_OWNED`) is enforced by `bsk` and preserved by KRYTH.
- Only subprocesses spawned by KRYTH are stopped on shutdown; pre-existing user daemons are reused and left running.

---

## Troubleshooting

- **Extension not connected**: Open `chrome://extensions` or `edge://extensions`, ensure the KRYTH Browser extension is enabled and paired, then retry your prompt.
- **Inspect diagnostics directly**: Run `bsk doctor` from the managed directory (`%LOCALAPPDATA%\KRYTH\browser\bsk.exe doctor` on Windows).
- **Debug logs**: Set `[browser] debug = true` in `config.toml` to enable `BSK_DEBUG=1`.
