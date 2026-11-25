"""Automated tests for KRYTH Browser (bsk) installer, readiness, MCP, and agent integration."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from config.config import ApprovalPolicy, Config, ExecutionMode, MCPServerConfig
from hooks.hook_system import HookSystem
from safety.approval import ApprovalContext, ApprovalDecision, ApprovalManager
from tools.browser.installer import (
    BrowserInstallError,
    BrowserInstaller,
    ChecksumMismatchError,
    InstalledBinary,
    ReleaseAsset,
    ReleaseManifest,
    UnsafeArchiveError,
    UnsupportedPlatformError,
    detect_platform_key,
    extract_archive_safely,
    get_managed_browser_dir,
)
from tools.browser.manager import (
    BROWSER_MCP_SERVER_NAME,
    BrowserManager,
    BrowserState,
    ExtensionReadiness,
    parse_doctor_output,
)
from tools.browser.setup_tool import BrowserSetupTool
from tools.base import ToolInvocation
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo
from tools.mcp.manager import MCPManager
from tools.registry import create_default_registry


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class _FakeHTTPResponse:
    def __init__(self, data: bytes) -> None:
        self._stream = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


# ===========================================================================
# 1. Installation & Security Tests
# ===========================================================================

class TestBrowserInstaller:

    def test_detect_platform_key(self):
        assert detect_platform_key("Windows", "AMD64") == "windows-x64"
        assert detect_platform_key("Linux", "x86_64") == "linux-x64"
        assert detect_platform_key("Linux", "aarch64") == "linux-arm64"
        assert detect_platform_key("Darwin", "arm64") == "darwin-arm64"
        assert detect_platform_key("Darwin", "x86_64") == "darwin-x64"

    def test_unsupported_platform_raises(self):
        with pytest.raises(UnsupportedPlatformError):
            detect_platform_key("Windows", "ARM64")
        with pytest.raises(UnsupportedPlatformError):
            detect_platform_key("FreeBSD", "amd64")

    def test_managed_browser_dir_override(self, tmp_path):
        target = tmp_path / "custom-browser"
        assert get_managed_browser_dir(target) == target.resolve()

    def test_compatible_cli_already_installed_skips_download(self, tmp_path):
        managed_dir = tmp_path / "browser"
        managed_dir.mkdir()
        exe = managed_dir / ("bsk.exe" if detect_platform_key().startswith("win") else "bsk")
        exe.write_bytes(b"fake-binary")

        installer = BrowserInstaller(managed_dir=managed_dir, min_version="0.5.0")
        with patch("tools.browser.installer.probe_binary_version", return_value="0.5.0"), \
             patch("tools.browser.installer.fetch_release_manifest") as mock_manifest:
            installed = installer.ensure_installed()

        assert installed.path == exe
        assert installed.version == "0.5.0"
        assert installed.managed is True
        mock_manifest.assert_not_called()

    def test_missing_cli_downloads_verifies_and_installs(self, tmp_path):
        managed_dir = tmp_path / "browser"
        plat = detect_platform_key()
        exe_name = "bsk.exe" if plat.startswith("win") else "bsk"
        zip_bytes = _make_zip_bytes({exe_name: b"bsk-v0.5.0-payload"})
        sha = hashlib.sha256(zip_bytes).hexdigest()

        manifest = ReleaseManifest(
            name="bsk",
            version="0.5.0",
            tag="cli-v0.5.0",
            release_url="https://example.invalid/release",
            assets={plat: ReleaseAsset(key=plat, url="https://example.invalid/bsk.zip", sha256=sha)},
        )

        installer = BrowserInstaller(managed_dir=managed_dir, min_version="0.5.0")
        with patch("tools.browser.installer.shutil.which", return_value=None), \
             patch("tools.browser.installer.fetch_release_manifest", return_value=manifest), \
             patch("tools.browser.installer.urlopen", return_value=_FakeHTTPResponse(zip_bytes)), \
             patch("tools.browser.installer.probe_binary_version", return_value="0.5.0"):
            installed = installer.ensure_installed()

        assert installed.path == managed_dir / exe_name
        assert installed.path.read_bytes() == b"bsk-v0.5.0-payload"
        assert installed.version == "0.5.0"
        assert (managed_dir / "install_meta.json").is_file()

    def test_invalid_checksum_raises_and_leaves_no_binary(self, tmp_path):
        managed_dir = tmp_path / "browser"
        plat = detect_platform_key()
        exe_name = "bsk.exe" if plat.startswith("win") else "bsk"
        zip_bytes = _make_zip_bytes({exe_name: b"tampered"})

        manifest = ReleaseManifest(
            name="bsk",
            version="0.5.0",
            tag="cli-v0.5.0",
            release_url="https://example.invalid/release",
            assets={plat: ReleaseAsset(key=plat, url="https://example.invalid/bsk.zip", sha256="0" * 64)},
        )

        installer = BrowserInstaller(managed_dir=managed_dir, min_version="0.5.0")
        with patch("tools.browser.installer.shutil.which", return_value=None), \
             patch("tools.browser.installer.fetch_release_manifest", return_value=manifest), \
             patch("tools.browser.installer.urlopen", return_value=_FakeHTTPResponse(zip_bytes)):
            with pytest.raises(ChecksumMismatchError):
                installer.ensure_installed()

        assert not (managed_dir / exe_name).exists()

    def test_interrupted_download_cleans_partial_files(self, tmp_path):
        managed_dir = tmp_path / "browser"
        plat = detect_platform_key()
        manifest = ReleaseManifest(
            name="bsk",
            version="0.5.0",
            tag="cli-v0.5.0",
            release_url="https://example.invalid/release",
            assets={plat: ReleaseAsset(key=plat, url="https://example.invalid/bsk.zip", sha256="a" * 64)},
        )

        class _BrokenStream:
            def read(self, size: int = -1) -> bytes:
                raise ConnectionResetError("connection dropped")
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return None

        installer = BrowserInstaller(managed_dir=managed_dir)
        with patch("tools.browser.installer.shutil.which", return_value=None), \
             patch("tools.browser.installer.fetch_release_manifest", return_value=manifest), \
             patch("tools.browser.installer.urlopen", return_value=_BrokenStream()):
            with pytest.raises(ConnectionResetError):
                installer.ensure_installed()

        leftover_parts = list(managed_dir.rglob("*.part"))
        assert leftover_parts == []

    def test_outdated_version_retains_working_binary_if_update_fails(self, tmp_path):
        managed_dir = tmp_path / "browser"
        managed_dir.mkdir()
        exe_name = "bsk.exe" if detect_platform_key().startswith("win") else "bsk"
        exe = managed_dir / exe_name
        exe.write_bytes(b"working-0.5.0")

        installer = BrowserInstaller(managed_dir=managed_dir, min_version="0.5.0", auto_update=True)
        with patch("tools.browser.installer.probe_binary_version", return_value="0.5.0"), \
             patch("tools.browser.installer.fetch_release_manifest", side_effect=BrowserInstallError("network down")):
            installed = installer.ensure_installed()

        assert installed.version == "0.5.0"
        assert exe.read_bytes() == b"working-0.5.0"

    def test_manifest_unavailable_raises_browser_install_error(self, tmp_path):
        installer = BrowserInstaller(managed_dir=tmp_path / "browser")
        with patch("tools.browser.installer.shutil.which", return_value=None), \
             patch("tools.browser.installer.urlopen", side_effect=OSError("DNS failure")):
            with pytest.raises(BrowserInstallError):
                installer.ensure_installed()

    def test_unsafe_archive_path_traversal_rejected(self, tmp_path):
        bad_zip = tmp_path / "evil.zip"
        bad_zip.write_bytes(_make_zip_bytes({"../../evil.txt": b"pwn"}))
        with pytest.raises(UnsafeArchiveError):
            extract_archive_safely(bad_zip, tmp_path / "out")


# ===========================================================================
# 2. Extension Readiness Diagnostics Tests
# ===========================================================================

class TestExtensionReadiness:

    def test_parse_doctor_json_states(self):
        assert parse_doctor_output(0, json.dumps({"extension_connected": True}), "").readiness == ExtensionReadiness.READY
        assert parse_doctor_output(1, json.dumps({"daemon_running": False}), "").readiness == ExtensionReadiness.DAEMON_UNAVAILABLE
        assert parse_doctor_output(1, json.dumps({"extension_installed": False}), "").readiness == ExtensionReadiness.NOT_INSTALLED
        assert parse_doctor_output(1, json.dumps({"extension_enabled": False}), "").readiness == ExtensionReadiness.DISABLED
        assert parse_doctor_output(1, json.dumps({"browser_running": False}), "").readiness == ExtensionReadiness.BROWSER_NOT_RUNNING
        assert parse_doctor_output(0, json.dumps({"extension_paired": False, "extension_connected": False}), "").readiness == ExtensionReadiness.NOT_PAIRED

    def test_parse_doctor_text_never_assumes_exit_zero_means_connected(self):
        ambiguous = parse_doctor_output(0, "bsk cli ok", "")
        assert ambiguous.connected is False
        assert ambiguous.readiness == ExtensionReadiness.NOT_PAIRED

        connected = parse_doctor_output(0, "Daemon: running\nExtension connected: true", "")
        assert connected.connected is True
        assert connected.readiness == ExtensionReadiness.READY

    def test_parse_real_bsk_doctor_output_with_unicode(self):
        sample = (
            "ok    bsk home writable                C:\\Users\\test\\.bsk\n"
            "FAIL  daemon running                   hint — use foreground\n"
            "FAIL  extension connected              daemon status unavailable\n"
        )
        res = parse_doctor_output(1, sample, "")
        assert res.connected is False
        assert res.readiness == ExtensionReadiness.DAEMON_UNAVAILABLE


# ===========================================================================
# 3. MCP Integration, Dynamic Registration & Lifecycle Tests
# ===========================================================================

class TestBrowserMCPAndAgentIntegration:

    @pytest.mark.asyncio
    async def test_mcp_connect_discovers_and_registers_browser_tools(self, tmp_path):
        cfg = Config(cwd=tmp_path)
        registry = create_default_registry(cfg)
        mcp_manager = MCPManager(cfg)

        discovered = [
            MCPToolInfo(
                name="bsk_session",
                description="Manage browser session",
                input_schema={"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
                server_name=BROWSER_MCP_SERVER_NAME,
            ),
            MCPToolInfo(
                name="bsk_page",
                description="Navigate and inspect page",
                input_schema={"type": "object", "properties": {"action": {"type": "string"}}},
                server_name=BROWSER_MCP_SERVER_NAME,
            ),
        ]

        async def fake_connect_server(name: str, server_cfg: MCPServerConfig) -> MCPClient:
            client = MCPClient(name=name, config=server_cfg, cwd=tmp_path)
            client.status = MCPServerStatus.CONNECTED
            client._tools = {t.name: t for t in discovered}
            mcp_manager._clients[name] = client
            return client

        fake_bin = InstalledBinary(path=tmp_path / "bsk.exe", version="0.5.0", managed=True)
        installer = MagicMock(spec=BrowserInstaller)
        installer.ensure_installed.return_value = fake_bin
        installer.get_installed.return_value = fake_bin
        installer.ensure_extension_files.return_value = None

        manager = BrowserManager(cfg, mcp_manager=mcp_manager, tool_registry=registry, installer=installer)
        setup_tool = registry.get("browser_setup")
        assert isinstance(setup_tool, BrowserSetupTool)
        setup_tool.set_browser_manager(manager)

        with patch.object(mcp_manager, "connect_server", side_effect=fake_connect_server), \
             patch("tools.browser.manager._run_cli_sync", return_value=(0, "Extension connected", "")):
            res = await registry.invoke("browser_setup", {}, tmp_path, HookSystem(cfg))

        assert res.success
        assert "browser__bsk_session" in res.metadata["registered_tools"]
        assert "browser__bsk_page" in res.metadata["registered_tools"]

        # Model schemas must immediately include newly registered browser tools
        schema_names = {
            s["function"]["name"] if "function" in s else s["name"]
            for s in registry.get_schemas()
        }
        assert "browser__bsk_session" in schema_names
        assert "browser__bsk_page" in schema_names
        # Every tool name must satisfy OpenAI/OpenRouter function-name validation
        import re
        assert all(re.match(r"^[a-zA-Z0-9_-]+$", n) for n in schema_names)
        # Existing KRYTH tools remain intact
        assert "read" in schema_names
        assert "bash" in schema_names

        # Schema & description preserved
        session_tool = registry.get("browser__bsk_session")
        assert session_tool is not None
        assert session_tool.description == "Manage browser session"
        assert session_tool.schema["required"] == ["url"]

        # Repeated setup does not duplicate tools
        with patch.object(mcp_manager, "connect_server", side_effect=fake_connect_server), \
             patch("tools.browser.manager._run_cli_sync", return_value=(0, "Extension connected", "")):
            await registry.invoke("browser_setup", {}, tmp_path, HookSystem(cfg))
        browser_tools = [t for t in registry.get_tools() if t.name.startswith("browser__")]
        assert len(browser_tools) == 2

        await manager.shutdown()
        assert manager.state == BrowserState.SHUTDOWN

    @pytest.mark.asyncio
    async def test_mcp_crash_triggers_error_status_and_health_check_reconnects(self, tmp_path):
        cfg = Config(cwd=tmp_path)
        registry = create_default_registry(cfg)
        mcp_manager = MCPManager(cfg)

        client = MCPClient(
            name=BROWSER_MCP_SERVER_NAME,
            config=MCPServerConfig(command="bsk", args=["mcp"]),
            cwd=tmp_path,
        )
        client.status = MCPServerStatus.CONNECTED
        client._client = MagicMock()
        client._client.call_tool = AsyncMock(side_effect=BrokenPipeError("mcp exited"))
        mcp_manager._clients[BROWSER_MCP_SERVER_NAME] = client

        with pytest.raises(BrokenPipeError):
            await client.call_tool("bsk_page", {})
        assert client.status == MCPServerStatus.ERROR

        manager = BrowserManager(cfg, mcp_manager=mcp_manager, tool_registry=registry)
        manager._installed = InstalledBinary(path=tmp_path / "bsk", version="0.5.0", managed=True)

        async def fake_reconnect(name: str, server_cfg: MCPServerConfig) -> MCPClient:
            new_client = MCPClient(name=name, config=server_cfg, cwd=tmp_path)
            new_client.status = MCPServerStatus.CONNECTED
            mcp_manager._clients[name] = new_client
            return new_client

        with patch.object(mcp_manager, "connect_server", side_effect=fake_reconnect):
            healthy = await manager.health_check()

        assert healthy is True
        assert manager.state == BrowserState.READY

    @pytest.mark.asyncio
    async def test_mcp_tool_error_result_does_not_disconnect_server(self, tmp_path):
        """An application-level MCP error (invalid_params / permission_denied) must NOT mark client ERROR."""
        client = MCPClient(
            name=BROWSER_MCP_SERVER_NAME,
            config=MCPServerConfig(command="bsk", args=["mcp"]),
            cwd=tmp_path,
        )
        client.status = MCPServerStatus.CONNECTED

        fake_result = MagicMock()
        fake_result.is_error = True
        fake_item = MagicMock()
        fake_item.text = '{"code":"invalid_params","exit_code":1}'
        fake_result.content = [fake_item]
        fake_result.structuredContent = None

        client._client = MagicMock()
        client._client.call_tool = AsyncMock(return_value=fake_result)

        res = await client.call_tool("bsk_session", {"action": "bad"})
        assert res["is_error"] is True
        assert "invalid_params" in res["output"]
        assert client.status == MCPServerStatus.CONNECTED
        client._client.call_tool.assert_awaited_once_with(
            "bsk_session", {"action": "bad"}, timeout=None, raise_on_error=False
        )

    @pytest.mark.asyncio
    async def test_existing_daemon_reused_and_not_killed_on_shutdown(self, tmp_path):
        cfg = Config(cwd=tmp_path)
        registry = create_default_registry(cfg)
        mcp_manager = MCPManager(cfg)
        manager = BrowserManager(cfg, mcp_manager=mcp_manager, tool_registry=registry)
        manager._installed = InstalledBinary(path=tmp_path / "bsk", version="0.5.0", managed=True)

        calls = []

        def fake_cli(args, timeout=10.0):
            calls.append(args)
            return 0, json.dumps({"daemon_running": True, "extension_connected": True}), ""

        with patch("tools.browser.manager._run_cli_sync", side_effect=fake_cli):
            ok = await manager.ensure_daemon()
            assert ok is True
            assert manager._owns_daemon is False
            await manager.shutdown()

        # Must NOT have invoked `daemon stop` on a pre-existing user daemon
        assert not any("stop" in c for c in calls)

    @pytest.mark.asyncio
    async def test_approval_policies_enforced_for_browser_mcp_tools(self, tmp_path):
        plan_mgr = ApprovalManager(ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.PLAN)
        ctx = ApprovalContext(tool_name="browser.bsk_interact", params={}, is_mutating=True, affected_paths=[])
        assert await plan_mgr.check_approval(ctx) == ApprovalDecision.REJECTED

        ask_mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.AUTO)
        assert await ask_mgr.check_approval(ctx) == ApprovalDecision.NEEDS_CONFIRMATION
