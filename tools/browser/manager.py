"""BrowserManager — lifecycle, extension readiness, and MCP integration for KRYTH Browser."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from config.config import Config, MCPServerConfig
from tools.browser.installer import (
    BrowserInstallError,
    BrowserInstaller,
    InstalledBinary,
)
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo
from tools.mcp.manager import MCPManager
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

BROWSER_MCP_SERVER_NAME = "browser"


class BrowserState(str, Enum):
    """Explicit lifecycle states for BrowserManager."""

    UNINITIALIZED = "uninitialized"
    INSTALLING = "installing"
    NEEDS_EXTENSION = "needs_extension"
    CONNECTING = "connecting"
    READY = "ready"
    ERROR = "error"
    SHUTDOWN = "shutdown"


class ExtensionReadiness(str, Enum):
    """Distinguishable extension and daemon readiness states."""

    NOT_INSTALLED = "not_installed"
    DISABLED = "disabled"
    NOT_PAIRED = "not_paired"
    BROWSER_NOT_RUNNING = "browser_not_running"
    DAEMON_UNAVAILABLE = "daemon_unavailable"
    READY = "ready"


@dataclass
class ExtensionStatus:
    """Result of probing KRYTH Browser extension & daemon readiness."""

    readiness: ExtensionReadiness
    connected: bool
    message: str
    instructions: str = ""
    extension_path: Path | None = None
    raw_diagnostics: str = ""


@dataclass
class BrowserSetupResult:
    """Structured outcome of `BrowserManager.ensure_ready()`."""

    ready: bool
    state: BrowserState
    version: str | None = None
    binary_path: Path | None = None
    extension_status: ExtensionStatus | None = None
    registered_tools: list[str] = field(default_factory=list)
    message: str = ""
    error: str | None = None


def _run_cli_sync(args: list[str], timeout: float = 15.0) -> tuple[int, str, str]:
    """Run a `bsk` CLI diagnostic command synchronously."""
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s: {' '.join(args)}"
    except OSError as exc:
        return 1, "", str(exc)


def parse_doctor_output(
    returncode: int,
    stdout: str,
    stderr: str,
) -> ExtensionStatus:
    """Parse `bsk doctor` output into an explicit ExtensionStatus.

    Never assumes returncode == 0 alone proves the extension is connected.
    """
    combined = f"{stdout}\n{stderr}".strip()
    lowered = combined.lower()

    # Try structured JSON first if `bsk doctor` outputs JSON.
    try:
        data = json.loads(stdout.strip()) if stdout.strip().startswith("{") else None
    except ValueError:
        data = None

    if isinstance(data, dict):
        ext_connected = bool(
            data.get("extension_connected")
            or data.get("connected")
            or (isinstance(data.get("extension"), dict) and data["extension"].get("connected"))
        )
        daemon_ok = data.get("daemon_running", data.get("daemon", True))
        browser_ok = data.get("browser_running", True)
        ext_installed = data.get("extension_installed", True)
        ext_enabled = data.get("extension_enabled", True)
        ext_paired = data.get("extension_paired", ext_connected)

        if not daemon_ok:
            return ExtensionStatus(
                readiness=ExtensionReadiness.DAEMON_UNAVAILABLE,
                connected=False,
                message="KRYTH Browser daemon is not running or unreachable.",
                raw_diagnostics=combined,
            )
        if not ext_installed:
            return ExtensionStatus(
                readiness=ExtensionReadiness.NOT_INSTALLED,
                connected=False,
                message="KRYTH Browser extension is not installed.",
                raw_diagnostics=combined,
            )
        if not ext_enabled:
            return ExtensionStatus(
                readiness=ExtensionReadiness.DISABLED,
                connected=False,
                message="KRYTH Browser extension is installed but disabled.",
                raw_diagnostics=combined,
            )
        if not browser_ok:
            return ExtensionStatus(
                readiness=ExtensionReadiness.BROWSER_NOT_RUNNING,
                connected=False,
                message="Chrome or Edge is not running.",
                raw_diagnostics=combined,
            )
        if not ext_paired or not ext_connected:
            return ExtensionStatus(
                readiness=ExtensionReadiness.NOT_PAIRED,
                connected=False,
                message="KRYTH Browser extension is not paired or not connected.",
                raw_diagnostics=combined,
            )
        return ExtensionStatus(
            readiness=ExtensionReadiness.READY,
            connected=True,
            message="KRYTH Browser extension is connected and ready.",
            raw_diagnostics=combined,
        )

    # Plain-text diagnostics fallback — check specific failure signals first.
    if any(
        tok in lowered
        for tok in (
            "fail  daemon running",
            "daemon not running",
            "daemon unavailable",
            "daemon status unavailable",
            "daemon ipc is unavailable",
            "daemon: stopped",
            "connection refused",
            "failed to connect to daemon",
        )
    ):
        return ExtensionStatus(
            readiness=ExtensionReadiness.DAEMON_UNAVAILABLE,
            connected=False,
            message="KRYTH Browser daemon is unavailable.",
            raw_diagnostics=combined,
        )
    if any(
        tok in lowered
        for tok in (
            "fail  extension connected",
            "0 browsers connected",
            "not paired",
            "unpaired",
            "pairing required",
            "disconnected",
            "not connected",
            "waiting for extension",
        )
    ):
        if "0 browsers connected" in lowered:
            return ExtensionStatus(
                readiness=ExtensionReadiness.BROWSER_NOT_RUNNING,
                connected=False,
                message="0 browsers connected to KRYTH Browser daemon (open Chrome/Edge with the extension enabled).",
                raw_diagnostics=combined,
            )
        return ExtensionStatus(
            readiness=ExtensionReadiness.NOT_PAIRED,
            connected=False,
            message="KRYTH Browser extension is installed but not paired/connected.",
            raw_diagnostics=combined,
        )
    if any(tok in lowered for tok in ("extension not installed", "no extension found", "extension: missing")):
        return ExtensionStatus(
            readiness=ExtensionReadiness.NOT_INSTALLED,
            connected=False,
            message="KRYTH Browser extension is not installed.",
            raw_diagnostics=combined,
        )
    if any(tok in lowered for tok in ("extension disabled", "extension: disabled")):
        return ExtensionStatus(
            readiness=ExtensionReadiness.DISABLED,
            connected=False,
            message="KRYTH Browser extension is installed but disabled in the browser.",
            raw_diagnostics=combined,
        )
    if any(tok in lowered for tok in ("browser not running", "chrome not running", "edge not running", "no browser")):
        return ExtensionStatus(
            readiness=ExtensionReadiness.BROWSER_NOT_RUNNING,
            connected=False,
            message="Chrome or Edge is not running.",
            raw_diagnostics=combined,
        )

    # Require positive connection evidence rather than blindly trusting exit code 0.
    positive_signals = (
        "ok    extension connected",
        "extension connected",
        "extension: connected",
        "paired: true",
        "connected: true",
        "extension ready",
        "all checks passed",
    )
    if returncode == 0 and any(sig in lowered for sig in positive_signals):
        return ExtensionStatus(
            readiness=ExtensionReadiness.READY,
            connected=True,
            message="KRYTH Browser extension is connected and ready.",
            raw_diagnostics=combined,
        )

    return ExtensionStatus(
        readiness=ExtensionReadiness.NOT_PAIRED,
        connected=False,
        message="Unable to confirm KRYTH Browser extension connection from diagnostics.",
        raw_diagnostics=combined,
    )


class BrowserManager:
    """Manages KRYTH Browser installation, daemon, extension readiness, and MCP tools."""

    def __init__(
        self,
        config: Config,
        mcp_manager: MCPManager,
        tool_registry: ToolRegistry,
        installer: BrowserInstaller | None = None,
    ) -> None:
        self.config = config
        self.mcp_manager = mcp_manager
        self.tool_registry = tool_registry
        browser_cfg = config.browser
        self.installer = installer or BrowserInstaller(
            managed_dir=browser_cfg.install_dir,
            manifest_url=browser_cfg.manifest_url,
            min_version=browser_cfg.min_version,
            auto_update=browser_cfg.auto_update,
            timeout=browser_cfg.connection_timeout,
        )
        self.state: BrowserState = BrowserState.UNINITIALIZED
        self._installed: InstalledBinary | None = None
        self._daemon_process: subprocess.Popen[Any] | None = None
        self._owns_daemon: bool = False
        self._registered_tool_names: list[str] = []
        self._setup_lock = asyncio.Lock()

    @property
    def registered_tools(self) -> list[str]:
        return list(self._registered_tool_names)

    def ensure_installed(
        self,
        progress_callback: Callable[[str], None] | None = None,
    ) -> InstalledBinary:
        """Ensure a compatible `bsk` binary is installed in the managed directory."""
        self.state = BrowserState.INSTALLING
        try:
            installed = self.installer.ensure_installed(progress_callback=progress_callback)
            self._installed = installed
            return installed
        except Exception:
            self.state = BrowserState.ERROR
            raise

    def check_version(self) -> str | None:
        """Return the installed `bsk` version, or None if not installed."""
        installed = self._installed or self.installer.get_installed()
        self._installed = installed
        return installed.version if installed else None

    async def check_extension(
        self,
        progress_callback: Callable[[str], None] | None = None,
    ) -> ExtensionStatus:
        """Inspect daemon and Chrome/Edge extension readiness via `bsk doctor`."""
        installed = self._installed or self.installer.get_installed()
        if installed is None:
            return ExtensionStatus(
                readiness=ExtensionReadiness.NOT_INSTALLED,
                connected=False,
                message="KRYTH Browser CLI (`bsk`) is not installed.",
            )

        rc, stdout, stderr = await asyncio.to_thread(
            _run_cli_sync,
            [str(installed.path), "doctor"],
            min(self.config.browser.connection_timeout, 15.0),
        )
        status = parse_doctor_output(rc, stdout, stderr)
        if not status.connected:
            ext_path = await asyncio.to_thread(
                self.installer.ensure_extension_files, progress_callback
            )
            status.extension_path = ext_path
            status.instructions = self._build_extension_instructions(status, ext_path)
        return status

    def _build_extension_instructions(
        self,
        status: ExtensionStatus,
        ext_path: Path | None,
    ) -> str:
        browser_name = (
            "Microsoft Edge"
            if self.config.browser.preferred_browser == "edge"
            else "Google Chrome or Microsoft Edge"
        )
        ext_url = (
            "edge://extensions"
            if self.config.browser.preferred_browser == "edge"
            else "chrome://extensions"
        )
        lines = [f"One-time setup required: {status.message}"]
        if status.readiness == ExtensionReadiness.BROWSER_NOT_RUNNING:
            lines.append(f"1. Open {browser_name}.")
        elif status.readiness == ExtensionReadiness.DISABLED:
            lines.append(f"1. Open {ext_url} and enable the KRYTH Browser extension.")
        else:
            store_url = (
                getattr(self.config.browser, "edge_store_url", "")
                or "https://microsoftedge.microsoft.com/addons/detail/kryth-browser/pdingipfcgbejbhdkobcfmdmdfblehan"
            ).strip()
            lines.append(
                f"1. Install KRYTH Browser from Microsoft Edge Add-ons: {store_url}"
            )
            if ext_path is not None:
                lines.append(
                    f"   (Or load unpacked in {browser_name} via {ext_url} -> Developer mode -> {ext_path})"
                )
        lines.append("4. Open the KRYTH Browser extension popup and complete pairing with the local daemon.")
        lines.append("5. Reply once paired to continue your task.")
        return "\n".join(lines)

    async def ensure_daemon(self) -> bool:
        """Reuse an existing healthy daemon or start one if needed.

        Returns True when daemon is confirmed running, False otherwise.
        """
        installed = self._installed or self.installer.get_installed()
        if installed is None:
            return False

        # Probe current daemon health first — never start a duplicate daemon.
        rc, stdout, stderr = await asyncio.to_thread(
            _run_cli_sync,
            [str(installed.path), "status", "--json"],
            10.0,
        )
        if rc == 0 and stdout.strip().startswith("{"):
            status = parse_doctor_output(rc, stdout, stderr)
            if status.readiness != ExtensionReadiness.DAEMON_UNAVAILABLE:
                return True

        # Attempt detached start first; if restricted (e.g. Windows Job Object
        # without breakaway), run `--foreground` as an owned child process.
        rc_start, out_start, err_start = await asyncio.to_thread(
            _run_cli_sync,
            [str(installed.path), "daemon", "start"],
            10.0,
        )
        if rc_start == 0:
            self._owns_daemon = True
            return True

        combined_start = f"{out_start}\n{err_start}".lower()
        if "foreground" in combined_start or "job object" in combined_start or rc_start != 0:
            if self._daemon_process is None or self._daemon_process.poll() is not None:
                try:
                    self._daemon_process = subprocess.Popen(
                        [str(installed.path), "daemon", "start", "--foreground"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        stdin=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    self._owns_daemon = True
                except OSError:
                    return False

            for _ in range(10):
                await asyncio.sleep(0.25)
                rc_chk, out_chk, _ = await asyncio.to_thread(
                    _run_cli_sync,
                    [str(installed.path), "status", "--json"],
                    5.0,
                )
                if rc_chk == 0 and out_chk.strip().startswith("{"):
                    return True
        return False

    async def connect_mcp(self) -> MCPClient:
        """Connect `bsk mcp` via KRYTH's existing MCPManager."""
        installed = self._installed or self.installer.get_installed()
        if installed is None:
            raise BrowserInstallError("KRYTH Browser CLI (`bsk`) is not installed.")

        self.state = BrowserState.CONNECTING
        env: dict[str, str] = {}
        if self._daemon_process is not None and self._daemon_process.poll() is None:
            env["BSK_AUTO_START"] = "0"
        if self.config.browser.debug:
            env["BSK_DEBUG"] = "1"
            env["RUST_LOG"] = "debug"

        server_cfg = MCPServerConfig(
            enabled=True,
            startup_timeout=self.config.browser.connection_timeout,
            command=str(installed.path),
            args=["mcp"],
            env=env,
            cwd=self.config.cwd,
        )
        client = await self.mcp_manager.connect_server(BROWSER_MCP_SERVER_NAME, server_cfg)
        if client.status != MCPServerStatus.CONNECTED:
            self.state = BrowserState.ERROR
            raise RuntimeError("Failed to connect to `bsk mcp` over stdio.")
        return client

    def discover_tools(self) -> list[MCPToolInfo]:
        """Return dynamically discovered tools from the connected browser MCP server."""
        client = self.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
        if client is None or client.status != MCPServerStatus.CONNECTED:
            return []
        return list(client.tools)

    def register_tools(self) -> list[str]:
        """Register discovered browser MCP tools under the `browser__` namespace."""
        self.mcp_manager.register_server_tools(
            BROWSER_MCP_SERVER_NAME,
            self.tool_registry,
            namespace_sep="__",
        )
        client = self.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
        if client is None:
            self._registered_tool_names = []
            return []

        names = [
            t.name for t in self.tool_registry.get_tools()
            if t.name.startswith(f"{BROWSER_MCP_SERVER_NAME}__")
        ]
        self._registered_tool_names = names
        return list(names)

    async def ensure_ready(
        self,
        progress_callback: Callable[[str], None] | None = None,
        require_extension: bool = False,
    ) -> BrowserSetupResult:
        """Install (if needed), check extension, connect MCP, and register tools."""
        async with self._setup_lock:
            if not self.config.browser.enabled:
                return BrowserSetupResult(
                    ready=False,
                    state=BrowserState.ERROR,
                    error="KRYTH Browser is disabled in configuration.",
                )

            existing_client = self.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
            if (
                not require_extension
                and self.state == BrowserState.READY
                and existing_client is not None
                and existing_client.status == MCPServerStatus.CONNECTED
                and self._registered_tool_names
            ):
                # Cached readiness still depends on the daemon; recover it if needed.
                if await self.ensure_daemon():
                    return BrowserSetupResult(
                        ready=True,
                        state=BrowserState.READY,
                        version=self._installed.version if self._installed else None,
                        binary_path=self._installed.path if self._installed else None,
                        registered_tools=list(self._registered_tool_names),
                        message=f"Browser connected ({len(self._registered_tool_names)} tools ready).",
                    )

            try:
                installed = await asyncio.to_thread(
                    self.ensure_installed, progress_callback
                )
            except Exception as exc:
                self.state = BrowserState.ERROR
                return BrowserSetupResult(
                    ready=False,
                    state=BrowserState.ERROR,
                    error=str(exc),
                    message=f"Browser installation failed: {exc}",
                )

            await self.ensure_daemon()
            ext_status = await self.check_extension(progress_callback=progress_callback)

            if require_extension and not ext_status.connected:
                self.state = BrowserState.NEEDS_EXTENSION
                return BrowserSetupResult(
                    ready=False,
                    state=BrowserState.NEEDS_EXTENSION,
                    version=installed.version,
                    binary_path=installed.path,
                    extension_status=ext_status,
                    message=ext_status.instructions or ext_status.message,
                )

            try:
                await self.connect_mcp()
                registered = self.register_tools()
            except Exception as exc:
                self.state = BrowserState.ERROR
                return BrowserSetupResult(
                    ready=False,
                    state=BrowserState.ERROR,
                    version=installed.version,
                    binary_path=installed.path,
                    extension_status=ext_status,
                    error=str(exc),
                    message=f"Failed to connect KRYTH Browser MCP server: {exc}",
                )

            self.state = BrowserState.READY
            msg = f"Browser connected ({len(registered)} tools ready)."
            if not ext_status.connected:
                msg = (
                    f"Browser MCP connected ({len(registered)} tools registered), "
                    f"but extension readiness reported: {ext_status.message}"
                )
            return BrowserSetupResult(
                ready=True,
                state=BrowserState.READY,
                version=installed.version,
                binary_path=installed.path,
                extension_status=ext_status,
                registered_tools=registered,
                message=msg,
            )

    async def health_check(self) -> bool:
        """Check MCP connection health and reconnect if the server terminated."""
        client = self.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
        if client is not None and client.status == MCPServerStatus.CONNECTED:
            return True
        if self._installed is None:
            return False
        try:
            await self.connect_mcp()
            self.register_tools()
            self.state = BrowserState.READY
            return True
        except Exception as exc:
            logger.warning(f"BrowserManager health check reconnect failed: {exc}")
            self.state = BrowserState.ERROR
            return False

    async def shutdown(self) -> None:
        """Cleanly disconnect owned MCP subprocesses and daemon processes."""
        try:
            await self.mcp_manager.disconnect_server(BROWSER_MCP_SERVER_NAME)
        except Exception as exc:
            logger.warning(f"Error disconnecting browser MCP server: {exc}")

        if self._owns_daemon and self._installed is not None:
            try:
                await asyncio.to_thread(
                    _run_cli_sync,
                    [str(self._installed.path), "daemon", "stop"],
                    5.0,
                )
            except Exception:
                pass
            self._owns_daemon = False

        if self._daemon_process is not None and self._daemon_process.poll() is None:
            try:
                self._daemon_process.terminate()
                self._daemon_process.wait(timeout=5)
            except Exception:
                try:
                    self._daemon_process.kill()
                except Exception:
                    pass
            self._daemon_process = None

        self.state = BrowserState.SHUTDOWN
