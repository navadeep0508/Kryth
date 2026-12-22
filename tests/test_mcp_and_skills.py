"""Comprehensive test suite for rebuilt MCP Python SDK pool and Open Agent Skills."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import io
import json
from pathlib import Path
import time
from types import SimpleNamespace
import zipfile

import pytest

from config import loader
from config.config import ApprovalPolicy, Config, ExecutionMode, MCPServerConfig, SkillsConfig
from config.loader import load_config, save_mcp_servers, save_skills_config
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService
from prompts.skills import get_skills_section
from prompts.system import get_system_prompt
from safety.approval import ApprovalContext, ApprovalDecision, ApprovalManager
from tools.base import ToolInvocation
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo
from tools.mcp.lazy_tools import MCPActivateTool, MCPSearchTool
from tools.mcp.manager import MCPManager
from tools.mcp.mcp_tool import MCPTool
from tools.registry import create_default_registry
from tools.skills.installer import (
    SkillInstallError,
    _parse_skills_find_output,
    find_skills,
    install_skill,
    remove_skill,
)
from tools.skills.loader import SkillLoader, parse_skill_frontmatter
from tools.skills.skill_tools import SkillLoadTool, SkillSearchTool


def _isolated_config_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg_dir = tmp_path / "app_cfg"
    data_dir = tmp_path / "app_data"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "config.toml"
    monkeypatch.setattr(loader, "get_config_dir", lambda: cfg_dir)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: cfg_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)
    monkeypatch.setattr(loader, "get_data_dir", lambda: data_dir)
    return cfg_path


def _write_skill(root: Path, name: str, description: str, body: str = "## Instructions\nDo work.\n") -> Path:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(
        f"---\nname: {name}\ndescription: {description}\nallowed-tools: read_file grep\n---\n\n{body}",
        encoding="utf-8",
    )
    return skill_dir


class _FakeSDKSession:
    def __init__(self, tools_pages: list[tuple[list[object], str | None]]) -> None:
        self._pages = list(tools_pages)
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.initialized = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def initialize(self):
        self.initialized = True
        return SimpleNamespace(serverInfo=SimpleNamespace(name="fake", version="1.0"))

    async def list_tools(self, cursor: str | None = None):
        if cursor is None:
            tools, next_cursor = self._pages[0]
        else:
            tools, next_cursor = self._pages[1]
        return SimpleNamespace(tools=tools, nextCursor=next_cursor)

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, object] | None = None,
        read_timeout_seconds: object = None,
    ):
        args = arguments or {}
        self.calls.append((name, args))
        if name == "fail_op":
            return SimpleNamespace(
                content=[SimpleNamespace(text="denied by server")],
                isError=True,
                structuredContent=None,
            )
        return SimpleNamespace(
            content=[SimpleNamespace(text=f"ok:{name}:{args.get('x', '')}")],
            isError=False,
            structuredContent={"ok": True},
        )


# ─── Config & TOML Persistence ──────────────────────────────────────────────


def test_mcp_and_skills_config_defaults_and_toml_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg_path = _isolated_config_env(tmp_path, monkeypatch)
    cfg_path.write_text('[model]\nname = "demo-model"\n', encoding="utf-8")

    defaults = Config(cwd=tmp_path)
    assert defaults.max_active_mcp_servers == 3
    assert defaults.skills.enabled is True
    assert defaults.skills.lazy is True

    servers = {
        "fs": MCPServerConfig(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-filesystem", "."],
            transport="stdio",
            enabled=True,
            eager=False,
            idle_timeout_sec=180,
        ),
        "remote": MCPServerConfig(
            url="https://example.com/mcp",
            headers={"Authorization": "Bearer secret-ref"},
            transport="streamable_http",
            enabled=True,
        ),
    }
    save_mcp_servers(servers, cwd=tmp_path)
    save_skills_config(
        SkillsConfig(enabled=True, lazy=True, disabled=["noisy-skill"], max_loaded_chars=12000),
        cwd=tmp_path,
    )

    loaded = load_config(cwd=tmp_path)
    assert loaded.model_name == "demo-model"
    assert "fs" in loaded.mcp_servers
    assert loaded.mcp_servers["fs"].eager is False
    assert loaded.mcp_servers["fs"].idle_timeout_sec == 180
    assert loaded.mcp_servers["remote"].transport == "streamable_http"
    assert loaded.mcp_servers["remote"].headers["Authorization"] == "Bearer secret-ref"
    assert loaded.skills.disabled == ["noisy-skill"]
    assert loaded.skills.max_loaded_chars == 12000


# ─── Official MCP Python SDK Client Lifecycle ───────────────────────────────


def test_mcp_client_official_sdk_stdio_pagination_and_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import tools.mcp.client as mcp_client_mod

    t1 = SimpleNamespace(
        name="read_doc",
        description="Read docs",
        inputSchema={"type": "object", "properties": {"x": {"type": "string"}}},
        annotations=SimpleNamespace(readOnlyHint=True, destructiveHint=False, idempotentHint=True),
    )
    t2 = SimpleNamespace(
        name="fail_op",
        description="Mutating failing op",
        inputSchema={"type": "object"},
        annotations=SimpleNamespace(readOnlyHint=False, destructiveHint=True, idempotentHint=False),
    )
    fake_session = _FakeSDKSession([([t1], "p2"), ([t2], None)])
    captured_params = {}

    @asynccontextmanager
    async def fake_stdio_client(server_params, errlog=None):
        captured_params["command"] = server_params.command
        captured_params["args"] = server_params.args
        captured_params["errlog"] = errlog
        yield ("read_stream", "write_stream")

    monkeypatch.setattr(mcp_client_mod, "stdio_client", fake_stdio_client)
    monkeypatch.setattr(mcp_client_mod, "ClientSession", lambda _r, _w: fake_session)

    client = MCPClient(
        name="docs",
        config=MCPServerConfig(command="python", args=["-m", "fake_server"]),
        cwd=tmp_path,
    )

    async def scenario():
        await client.connect()
        assert client.status == MCPServerStatus.CONNECTED
        assert len(client.tools) == 2
        assert client.tools[0].read_only_hint is True
        assert client.tools[1].destructive_hint is True

        res_ok = await client.call_tool("read_doc", {"x": "42"})
        assert res_ok["is_error"] is False
        assert "ok:read_doc:42" in res_ok["output"]

        res_err = await client.call_tool("fail_op", {})
        assert res_err["is_error"] is True
        assert "denied by server" in res_err["output"]

        await client.disconnect()
        assert client.status == MCPServerStatus.DISCONNECTED
        assert client.tools == []

    asyncio.run(scenario())
    assert Path(captured_params["command"]).stem.lower() == "python"
    assert captured_params["errlog"] is not None


def test_mcp_client_http_auto_fallback_to_sse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import tools.mcp.client as mcp_client_mod

    t1 = SimpleNamespace(name="search", description="Search", inputSchema={}, annotations=None)
    fake_session = _FakeSDKSession([([t1], None)])
    attempted: list[str] = []

    @asynccontextmanager
    async def failing_streamable_http(url, **_kwargs):
        attempted.append(f"streamable_http:{url}")
        raise RuntimeError("405 Method Not Allowed")
        yield (None, None, None)

    @asynccontextmanager
    async def working_sse(url, headers=None, **_kwargs):
        attempted.append(f"sse:{url}")
        yield ("r", "w")

    monkeypatch.setattr(mcp_client_mod, "streamable_http_client", failing_streamable_http)
    monkeypatch.setattr(mcp_client_mod, "sse_client", working_sse)
    monkeypatch.setattr(mcp_client_mod, "ClientSession", lambda _r, _w: fake_session)

    client = MCPClient(
        name="remote",
        config=MCPServerConfig(url="https://example.com/sse", headers={"X-Test": "1"}),
        cwd=tmp_path,
    )

    async def scenario():
        await client.connect()
        assert client.status == MCPServerStatus.CONNECTED
        assert [t.name for t in client.tools] == ["search"]
        await client.disconnect()

    asyncio.run(scenario())
    assert attempted == [
        "streamable_http:https://example.com/sse",
        "sse:https://example.com/sse",
    ]


# ─── Annotation-Aware ApprovalManager Gating ─────────────────────────────────


def test_mcp_tool_annotations_and_approval_manager(tmp_path: Path):
    cfg = Config(cwd=tmp_path, execution_mode=ExecutionMode.MANUAL, approval=ApprovalPolicy.ON_REQUEST)
    client = MCPClient(name="srv", config=MCPServerConfig(command="node"), cwd=tmp_path)

    ro_tool = MCPTool(
        config=cfg,
        client=client,
        tool_info=MCPToolInfo(name="get_items", description="Read items", input_schema={}, read_only_hint=True),
        name="srv__get_items",
    )
    danger_tool = MCPTool(
        config=cfg,
        client=client,
        tool_info=MCPToolInfo(
            name="drop_table",
            description="Drop data",
            input_schema={},
            read_only_hint=False,
            destructive_hint=True,
        ),
        name="srv__drop_table",
    )

    assert ro_tool.is_mutating({}) is False
    assert asyncio.run(ro_tool.get_confirmation(ToolInvocation(cwd=tmp_path, params={}))) is None

    assert danger_tool.is_mutating({}) is True
    conf = asyncio.run(danger_tool.get_confirmation(ToolInvocation(cwd=tmp_path, params={})))
    assert conf is not None
    assert conf.is_dangerous is True

    prompted: list[str] = []

    async def deny_prompt(c):
        prompted.append(c.tool_name)
        return ApprovalDecision.REJECTED

    am = ApprovalManager(
        approval_policy=ApprovalPolicy.AUTO,
        cwd=tmp_path,
        confimation_callback=deny_prompt,
        execution_mode=ExecutionMode.AUTO,
    )
    ro_ctx = ApprovalContext(
        tool_name=ro_tool.name,
        params={},
        affected_paths=[],
        is_mutating=ro_tool.is_mutating({}),
    )
    danger_ctx = ApprovalContext(
        tool_name=danger_tool.name,
        params={},
        affected_paths=[],
        is_mutating=danger_tool.is_mutating({}),
        is_dangerous=bool(conf.is_dangerous),
    )
    assert asyncio.run(am.check_approval(ro_ctx)) == ApprovalDecision.APPROVED
    assert asyncio.run(am.check_approval(danger_ctx)) == ApprovalDecision.NEEDS_CONFIRMATION
    # A denying callback is a plain refusal: request_confirmation returns a
    # strict bool, never a truthy enum that could authorize the tool.
    assert asyncio.run(am.request_confirmation(conf)) is False
    assert prompted == ["srv__drop_table"]

    plan_am = ApprovalManager(
        approval_policy=ApprovalPolicy.YOLO,
        cwd=tmp_path,
        execution_mode=ExecutionMode.PLAN,
    )
    assert asyncio.run(plan_am.check_approval(danger_ctx)) == ApprovalDecision.REJECTED


# ─── Lazy Pool, Registry Gating, LRU & Idle Eviction ─────────────────────────


def test_mcp_lazy_startup_activation_and_lru_eviction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cache_dir = tmp_path / "cache"
    cfg = Config(
        cwd=tmp_path,
        execution_mode=ExecutionMode.MANUAL,
        approval=ApprovalPolicy.ON_REQUEST,
        max_active_mcp_servers=2,
        mcp_servers={
            "s1": MCPServerConfig(command="echo", args=["1"], enabled=True, eager=False, idle_timeout_sec=60),
            "s2": MCPServerConfig(command="echo", args=["2"], enabled=True, eager=False, idle_timeout_sec=60),
            "s3": MCPServerConfig(command="echo", args=["3"], enabled=True, eager=False, idle_timeout_sec=60),
        },
    )
    manager = MCPManager(cfg, cache_dir=cache_dir)

    connect_calls: list[str] = []

    async def fake_connect(self: MCPClient) -> None:
        connect_calls.append(self.name)
        self.status = MCPServerStatus.CONNECTED
        self._client = object()
        self.last_used_at = time.monotonic()
        self._tools = {
            f"ping_{self.name}": MCPToolInfo(
                name=f"ping_{self.name}",
                description=f"Ping {self.name}",
                input_schema={"type": "object", "properties": {}},
                read_only_hint=True,
            )
        }

    async def fake_disconnect(self: MCPClient) -> None:
        self.status = MCPServerStatus.DISCONNECTED
        self._client = None
        self._tools = {}

    monkeypatch.setattr(MCPClient, "connect", fake_connect)
    monkeypatch.setattr(MCPClient, "disconnect", fake_disconnect)

    registry = create_default_registry(cfg)
    mcp_search = registry.get("mcp_search")
    mcp_activate = registry.get("mcp_activate")
    assert isinstance(mcp_search, MCPSearchTool)
    assert isinstance(mcp_activate, MCPActivateTool)
    mcp_search.set_mcp_manager(manager)
    mcp_activate.set_context(manager, registry)

    async def scenario():
        await manager.initialize()
        # Zero idle processes spawned for non-eager servers!
        assert connect_calls == []
        assert len(manager.clients) == 0

        schema_names = {s["name"] for s in registry.get_schemas()}
        assert "mcp_search" in schema_names
        assert "mcp_activate" in schema_names
        assert "skill_search" in schema_names
        assert "skill_load" in schema_names

        # Activate s1 & s2 via MCPActivateTool
        r1 = await mcp_activate.execute(ToolInvocation(cwd=tmp_path, params={"server": "s1"}))
        assert r1.success
        r2 = await mcp_activate.execute(ToolInvocation(cwd=tmp_path, params={"server": "s2"}))
        assert r2.success
        assert {c.name for c in manager.clients} == {"s1", "s2"}

        # Make s1 older than s2 so s1 is evicted when s3 connects (cap=2)
        manager.get_client("s1").last_used_at -= 100.0  # type: ignore[union-attr]
        r3 = await mcp_activate.execute(ToolInvocation(cwd=tmp_path, params={"server": "s3"}))
        assert r3.success
        assert {c.name for c in manager.clients} == {"s2", "s3"}

        active_names = {s["name"] for s in registry.get_schemas()}
        assert "s1__ping_s1" not in active_names
        assert "s2__ping_s2" in active_names
        assert "s3__ping_s3" in active_names

        # Reload manager with cold cache: catalog JSON retains tool definitions!
        manager2 = MCPManager(cfg, cache_dir=cache_dir)
        await manager2.initialize()
        matches = manager2.search_catalog(query="ping_s1")
        assert any(m["server"] == "s1" for m in matches)

        # Idle eviction disconnects expired clients and removes schemas
        manager.get_client("s2").last_used_at -= 120.0  # type: ignore[union-attr]
        evicted = await manager.evict_idle(registry)
        assert evicted == ["s2"]
        assert "s2__ping_s2" not in {s["name"] for s in registry.get_schemas()}

    asyncio.run(scenario())


# ─── Open Agent Skills Engine ────────────────────────────────────────────────


def test_skill_frontmatter_precedence_lazy_load_and_traversal_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    user_root = tmp_path / "home" / ".agents" / "skills"
    kryth_root = tmp_path / ".kryth" / "skills"
    agents_root = tmp_path / ".agents" / "skills"

    _write_skill(user_root, "shared-skill", "User copy", body="USER BODY")
    _write_skill(kryth_root, "shared-skill", "Kryth workspace copy", body="KRYTH BODY")
    top_dir = _write_skill(agents_root, "shared-skill", "Agents highest-precedence copy", body="AGENTS BODY")
    (top_dir / "references").mkdir(exist_ok=True)
    (top_dir / "references" / "notes.md").write_text("SECRET NOTES", encoding="utf-8")

    # Hidden from model index via disable-model-invocation
    _write_skill(agents_root, "hidden-skill", "Hidden skill")
    hidden_md = agents_root / "hidden-skill" / "SKILL.md"
    hidden_md.write_text(
        "---\nname: hidden-skill\ndescription: Hidden\ndisable-model-invocation: true\n---\nHidden body\n",
        encoding="utf-8",
    )

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    index = loader_inst.discover(force=True)
    assert "shared-skill" in index
    assert index["shared-skill"].description == "Agents highest-precedence copy"
    assert index["hidden-skill"].disable_model_invocation is True

    # Prompt stays compact (index only, not full bodies/references, excluding disable-model-invocation)
    prompt_section = get_skills_section(cfg)
    assert "shared-skill" in prompt_section
    assert "hidden-skill" not in prompt_section
    assert "AGENTS BODY" not in prompt_section
    assert len(prompt_section) < 13000
    assert "Installed Skills Index (Lazy)" in get_system_prompt(cfg)

    search_tool = SkillSearchTool(cfg, loader_inst)
    load_tool = SkillLoadTool(cfg, loader_inst)

    async def scenario():
        sr = await search_tool.execute(ToolInvocation(cwd=tmp_path, params={"query": "precedence"}))
        assert sr.success
        assert "shared-skill" in sr.output

        lr = await load_tool.execute(ToolInvocation(cwd=tmp_path, params={"name": "shared-skill"}))
        assert lr.success
        assert "AGENTS BODY" in lr.output

        rr = await load_tool.execute(
            ToolInvocation(cwd=tmp_path, params={"name": "shared-skill", "resource": "references/notes.md"})
        )
        assert rr.success
        assert "SECRET NOTES" in rr.output

        bad = await load_tool.execute(
            ToolInvocation(cwd=tmp_path, params={"name": "shared-skill", "resource": "../../outside.txt"})
        )
        assert not bad.success
        assert "escapes" in (bad.error or "").lower()

    asyncio.run(scenario())


# ─── Vercel Skills CLI & GitHub Archive Installer ───────────────────────────


def test_vercel_skills_find_and_github_archive_install_and_remove(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import tools.skills.installer as installer_mod

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    # Parse ANSI-colored `npx skills find` output
    sample_out = "\x1b[36mvercel-labs/agent-skills@react-best-practices\x1b[0m  https://skills.sh/..."
    parsed = _parse_skills_find_output(sample_out)
    assert len(parsed) == 1
    assert parsed[0].name == "react-best-practices"
    assert parsed[0].source == "vercel-labs/agent-skills"

    # Reject shell injection in source/query
    with pytest.raises(SkillInstallError):
        asyncio.run(find_skills("foo; rm -rf /", cwd=tmp_path))
    with pytest.raises(SkillInstallError):
        asyncio.run(install_skill(cfg, "owner/repo && whoami"))

    # Mock HTTPS GitHub zip archive fallback when `npx` is unavailable
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "repo-main/skills/my-demo/SKILL.md",
            "---\nname: my-demo\ndescription: Archive installed skill\n---\n\nHello from archive\n",
        )
        zf.writestr("repo-main/skills/my-demo/scripts/run.py", "print('ok')\n")
    archive_bytes = buf.getvalue()

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, _n=-1):
            return archive_bytes

    monkeypatch.setattr(installer_mod, "_find_npx", lambda: None)
    monkeypatch.setattr(installer_mod.urllib.request, "urlopen", lambda _req, timeout=20: _Resp())

    result = asyncio.run(install_skill(cfg, "acme/skills-pack", skill_name="my-demo"))
    assert result.method == "github_archive"
    assert result.name == "my-demo"
    assert (tmp_path / ".agents" / "skills" / "my-demo" / "SKILL.md").is_file()
    assert (tmp_path / ".agents" / ".skill-lock.json").is_file()

    assert remove_skill(cfg, "my-demo") is True
    assert not (tmp_path / ".agents" / "skills" / "my-demo").exists()


# ─── Bridge Service Skills & MCP Handlers ────────────────────────────────────


def test_bridge_service_skills_and_mcp_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    _write_skill(tmp_path / ".agents" / "skills", "alpha-skill", "Alpha summary")

    cfg = Config(cwd=tmp_path)
    emitted = []

    async def fake_emit(event):
        emitted.append(event)

    service = KrythService(cfg, emit=fake_emit)
    dummy_cm = SimpleNamespace(refresh_calls=0, refresh_system_prompt=lambda _t=None: setattr(dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1))
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=SimpleNamespace(get_tools=lambda: [], unregister_mcp_server=lambda _n: None),
            mcp_manager=SimpleNamespace(
                clients=[],
                get_catalog_summary=lambda: [],
                disconnect_server=lambda _n: asyncio.sleep(0),
            ),
        )
    )  # type: ignore[assignment]

    async def scenario():
        await service.handle_command(CommandRequest(type="list_skills", id="s1", payload={}))
        await service.handle_command(
            CommandRequest(type="toggle_skill", id="s2", payload={"name": "alpha-skill", "enabled": False})
        )
        assert "alpha-skill" in cfg.skills.disabled
        assert dummy_cm.refresh_calls >= 1

        await service.handle_command(
            CommandRequest(type="remove_skill", id="s3", payload={"name": "alpha-skill"})
        )
        assert not (tmp_path / ".agents" / "skills" / "alpha-skill").exists()

    asyncio.run(scenario())
    cmds = [(e.data.get("command"), e.data.get("ok")) for e in emitted if e.type == "command_result"]
    assert ("list_skills", True) in cmds
    assert ("toggle_skill", True) in cmds
    assert ("remove_skill", True) in cmds


def test_mcp_secrets_telemetry_handshake_sleep_pool_and_create_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from config import keyring_store

    cfg_path = _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    creds_path = tmp_path / "credentials.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: creds_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: creds_path)

    cfg = Config(cwd=tmp_path, max_active_mcp_servers=3)
    emitted = []

    async def fake_emit(event):
        emitted.append(event)

    service = KrythService(cfg, emit=fake_emit)
    registry = create_default_registry(cfg)
    manager = MCPManager(cfg, cache_dir=tmp_path / "cache")
    dummy_cm = SimpleNamespace(
        refresh_calls=0,
        refresh_system_prompt=lambda _t=None: setattr(dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1),
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=registry,
            mcp_manager=manager,
        )
    )  # type: ignore[assignment]

    connect_events: list[str] = []
    disconnect_events: list[str] = []

    async def fake_connect(self: MCPClient) -> None:
        connect_events.append(self.name)
        self.status = MCPServerStatus.CONNECTED
        self._client = object()
        self.last_used_at = time.monotonic()
        self._tools = {
            "read_file": MCPToolInfo(
                name="read_file",
                description="Read workspace file",
                input_schema={"type": "object"},
                server_name=self.name,
                read_only_hint=True,
                destructive_hint=False,
            ),
            "delete_file": MCPToolInfo(
                name="delete_file",
                description="Delete file",
                input_schema={"type": "object"},
                server_name=self.name,
                read_only_hint=False,
                destructive_hint=True,
            ),
        }

    async def fake_disconnect(self: MCPClient) -> None:
        disconnect_events.append(self.name)
        self.status = MCPServerStatus.DISCONNECTED
        self._client = None
        self._tools = {}

    monkeypatch.setattr(MCPClient, "connect", fake_connect)
    monkeypatch.setattr(MCPClient, "disconnect", fake_disconnect)

    async def scenario():
        # 1. Test temporary handshake before saving -> connects & disconnects without leaving orphans
        await service.handle_command(
            CommandRequest(
                type="test_mcp",
                id="tm1",
                payload={
                    "name": "probe-srv",
                    "command": "npx",
                    "args": ["-y", "fake-srv"],
                    "env": {"API_SECRET": "raw-token-value"},
                },
            )
        )
        assert "probe-srv" in connect_events
        assert "probe-srv" in disconnect_events

        # 2. Add MCP server with secret -> stored in keyring ref, NEVER leaked in TOML or emitted events
        await service.handle_command(
            CommandRequest(
                type="add_mcp",
                id="am1",
                payload={
                    "name": "gh-srv",
                    "command": "npx",
                    "args": ["-y", "@modelcontextprotocol/server-github"],
                    "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_secret_12345"},
                    "enabled": True,
                    "eager": False,
                },
            )
        )
        assert cfg.mcp_servers["gh-srv"].env["GITHUB_PERSONAL_ACCESS_TOKEN"].startswith("${KEYRING:")
        assert keyring_store.resolve_mcp_value(
            "gh-srv",
            cfg.mcp_servers["gh-srv"].env["GITHUB_PERSONAL_ACCESS_TOKEN"],
        ) == "ghp_secret_12345"
        assert "ghp_secret_12345" not in cfg_path.read_text(encoding="utf-8")

        # 3. Check telemetry in list_mcp
        await service.handle_command(CommandRequest(type="list_mcp", id="lm1", payload={}))

        # 4. Sleep server frees RAM (disconnect_mcp) while remaining enabled in config
        await service.handle_command(
            CommandRequest(type="disconnect_mcp", id="dm1", payload={"name": "gh-srv"})
        )
        assert manager.get_client("gh-srv") is None
        assert cfg.mcp_servers["gh-srv"].enabled is True
        assert "gh-srv__read_file" not in {s["name"] for s in registry.get_schemas()}

        # 5. Update pool config safely without clobbering config sections
        cfg_path_before = cfg_path.read_text(encoding="utf-8")
        assert "mcp_servers" in cfg_path_before
        await service.handle_command(
            CommandRequest(
                type="set_mcp_pool_config",
                id="pc1",
                payload={"max_active_mcp_servers": 2, "idle_timeout_sec": 120},
            )
        )
        assert cfg.max_active_mcp_servers == 2
        assert cfg.mcp_servers["gh-srv"].idle_timeout_sec == 120

        # 6. Create local SKILL.md safely and refresh prompt
        await service.handle_command(
            CommandRequest(
                type="create_skill",
                id="cs1",
                payload={"name": "custom-review", "description": "Custom repo checks"},
            )
        )
        assert (tmp_path / ".agents" / "skills" / "custom-review" / "SKILL.md").is_file()
        assert dummy_cm.refresh_calls >= 1

        # 7. Remove server cleans up keyring secret too
        await service.handle_command(
            CommandRequest(type="remove_mcp", id="rm1", payload={"name": "gh-srv"})
        )
        assert "gh-srv" not in cfg.mcp_servers

    asyncio.run(scenario())

    # Assert NO emitted event anywhere ever leaked the raw API key
    serialized_events = json.dumps([{"type": e.type, "data": e.data} for e in emitted])
    assert "ghp_secret_12345" not in serialized_events

    test_res = next(e for e in emitted if e.data.get("command") == "test_mcp")
    assert test_res.data["ok"] is True
    tools_meta = test_res.data["data"]["discovered_tools"]
    assert any(t["name"] == "read_file" and t["mutating"] is False for t in tools_meta)
    assert any(t["name"] == "delete_file" and t["mutating"] is True for t in tools_meta)

    list_res = next(
        e for e in reversed(emitted) if e.data.get("command") == "list_mcp" and e.request_id == "lm1"
    )
    client_row = next(c for c in list_res.data["data"]["clients"] if c["name"] == "gh-srv")
    assert client_row["connected"] is True
    assert client_row["idle_remaining_sec"] is not None
    assert client_row["env_keys"] == ["GITHUB_PERSONAL_ACCESS_TOKEN"]
    assert list_res.data["data"]["pool"]["max_active_mcp_servers"] == 3


def test_win32_stdio_command_normalization_and_real_cmd_spawn_no_banner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import sys
    from tools.mcp.client import _prepare_stdio_command_and_args, _stdio_child_env

    # Child env defaults inject silent npm + NO_COLOR while preserving user overrides.
    child_env = _stdio_child_env("srv", {"NO_COLOR": "0", "CUSTOM_FLAG": "yes"})
    assert child_env["npm_config_loglevel"] == "silent"
    assert child_env["NO_COLOR"] == "0"
    assert child_env["CUSTOM_FLAG"] == "yes"

    if sys.platform != "win32":
        pytest.skip("Windows cmd.exe / .cmd shim spawn verification requires win32")

    # Reject interactive cmd.exe forms.
    with pytest.raises(ValueError, match="interactive"):
        _prepare_stdio_command_and_args("cmd.exe", [])
    with pytest.raises(ValueError, match="interactive"):
        _prepare_stdio_command_and_args("cmd", ["/k", "echo", "hi"])

    # Unwrap cmd.exe wrapping python directly to python.exe.
    unwrapped_cmd, unwrapped_args = _prepare_stdio_command_and_args("cmd", ["/c", sys.executable, "-V"])
    assert Path(unwrapped_cmd).stem.lower().startswith("python")
    assert unwrapped_args == ["-V"]

    # Create a minimal real stdio MCP server + `.cmd` batch shim inside a directory containing spaces.
    shim_dir = tmp_path / "mcp shim dir"
    shim_dir.mkdir(parents=True, exist_ok=True)
    server_py = shim_dir / "mini_mcp.py"
    server_py.write_text(
        """
import json, sys

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    msg_id = msg.get("id")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "win-shim-test", "version": "1.0.0"},
            },
        }
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "tools": [
                    {
                        "name": "echo_win",
                        "description": "Echo over clean Windows stdio",
                        "inputSchema": {"type": "object", "properties": {"v": {"type": "string"}}},
                        "annotations": {"readOnlyHint": True, "destructiveHint": False},
                    }
                ]
            },
        }
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
    elif method == "tools/call":
        args = (msg.get("params") or {}).get("arguments") or {}
        resp = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [{"type": "text", "text": f"clean:{args.get('v', '')}"}],
                "isError": False,
            },
        }
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
""".strip()
        + "\n",
        encoding="utf-8",
    )

    shim_cmd = shim_dir / "run_mcp.cmd"
    shim_cmd.write_text(f'@echo off\r\n"{sys.executable}" -u "{server_py}" %*\r\n', encoding="utf-8")

    # Normalization for .cmd shim must use non-interactive `/d /s /c` flags.
    norm_cmd, norm_args = _prepare_stdio_command_and_args(str(shim_cmd), ["--unused"])
    assert Path(norm_cmd).name.lower() == "cmd.exe"
    assert norm_args[:3] == ["/d", "/s", "/c"]

    # Simulate `--windowed` executable where sys.stderr is None.
    monkeypatch.setattr(sys, "stderr", None)

    client = MCPClient(
        name="win-shim",
        config=MCPServerConfig(
            command=str(shim_cmd),
            args=[],
            env={"SHIM_OK": "1"},
            transport="stdio",
            startup_timeout=10.0,
        ),
        cwd=tmp_path,
    )

    async def scenario():
        await client.connect()
        assert client.status == MCPServerStatus.CONNECTED, f"Unexpected error: {client.last_error}"
        assert [t.name for t in client.tools] == ["echo_win"]
        assert client.tools[0].read_only_hint is True
        res = await client.call_tool("echo_win", {"v": "no-banner"})
        assert res["is_error"] is False
        assert res["output"] == "clean:no-banner"
        await client.disconnect()
        assert client.status == MCPServerStatus.DISCONNECTED

    asyncio.run(scenario())


def test_manual_json_mcp_paste_test_mcp_and_local_skill_workflows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from config import keyring_store

    cfg_path = _isolated_config_env(tmp_path, monkeypatch)
    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    creds_path = tmp_path / "credentials.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: creds_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: creds_path)

    cfg = Config(cwd=tmp_path)
    emitted = []

    async def fake_emit(event):
        emitted.append(event)

    service = KrythService(cfg, emit=fake_emit)
    registry = create_default_registry(cfg)
    manager = MCPManager(cfg, cache_dir=tmp_path / "cache")
    dummy_cm = SimpleNamespace(
        refresh_calls=0,
        refresh_system_prompt=lambda _t=None: setattr(dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1),
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=registry,
            mcp_manager=manager,
        )
    )  # type: ignore[assignment]

    async def fake_connect(self: MCPClient) -> None:
        if self.name == "broken-srv":
            self.status = MCPServerStatus.ERROR
            self.last_error = "simulated handshake error"
            self._tools = {}
            return
        self.status = MCPServerStatus.CONNECTED
        self.last_error = None
        self._client = object()
        self.last_used_at = time.monotonic()
        self._tools = {
            "inspect_repo": MCPToolInfo(
                name="inspect_repo",
                description="Inspect repo",
                input_schema={"type": "object"},
                server_name=self.name,
                read_only_hint=True,
                destructive_hint=False,
            )
        }

    async def fake_disconnect(self: MCPClient) -> None:
        self.status = MCPServerStatus.DISCONNECTED
        self._client = None
        self._tools = {}

    monkeypatch.setattr(MCPClient, "connect", fake_connect)
    monkeypatch.setattr(MCPClient, "disconnect", fake_disconnect)

    # Local skill folder with bundled scripts/ helper
    local_src_skill = tmp_path / "external_source_skill"
    (local_src_skill / "scripts").mkdir(parents=True, exist_ok=True)
    (local_src_skill / "SKILL.md").write_text(
        "---\nname: local-audit\ndescription: Local folder imported skill\nallowed-tools: read_file grep\n---\n\n# Audit\nCheck invariants.\n",
        encoding="utf-8",
    )
    (local_src_skill / "scripts" / "check.py").write_text("print('audit-ok')\n", encoding="utf-8")

    async def scenario():
        # 1. Paste standard mcpServers JSON snippet via add_mcp
        await service.handle_command(
            CommandRequest(
                type="add_mcp",
                id="json-add",
                payload={
                    "raw_json": json.dumps(
                        {
                            "mcpServers": {
                                "json-fs": {
                                    "command": "npx",
                                    "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
                                    "env": {"DEMO_TOKEN": "tok_secret_999"},
                                }
                            }
                        }
                    )
                },
            )
        )
        assert "json-fs" in cfg.mcp_servers
        assert cfg.mcp_servers["json-fs"].env["DEMO_TOKEN"].startswith("${KEYRING:")
        assert "tok_secret_999" not in cfg_path.read_text(encoding="utf-8")

        # 2. Remove env key while preserving config via removed_env_keys
        await service.handle_command(
            CommandRequest(
                type="add_mcp",
                id="json-rm-env",
                payload={
                    "name": "json-fs",
                    "command": "npx",
                    "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
                    "removed_env_keys": ["DEMO_TOKEN"],
                },
            )
        )
        assert "DEMO_TOKEN" not in cfg.mcp_servers["json-fs"].env

        # 3. Failed test_mcp must report ok=False instead of succeeding silently
        await service.handle_command(
            CommandRequest(
                type="test_mcp",
                id="tm-fail",
                payload={"name": "broken-srv", "command": "npx"},
            )
        )

        # 4. Successful test_mcp with JSON paste reports tool_count + annotations
        await service.handle_command(
            CommandRequest(
                type="test_mcp",
                id="tm-json",
                payload={"raw_json": json.dumps({"mcpServers": {"json-probe": {"command": "npx"}}})},
            )
        )

        # 5. Create global skill with allowed-tools frontmatter & prompt refresh
        await service.handle_command(
            CommandRequest(
                type="create_skill",
                id="cs-global",
                payload={
                    "name": "global-style",
                    "description": "Shared personal style rules",
                    "scope": "user",
                    "allowed_tools": ["read_file", "grep"],
                    "instructions": "# Style\nFollow project guidelines.",
                },
            )
        )
        global_md = fake_home / ".agents" / "skills" / "global-style" / "SKILL.md"
        assert global_md.is_file()
        assert "allowed-tools: read_file grep" in global_md.read_text(encoding="utf-8")

        # 6. Import local folder skill, inspect bundled scripts/check.py, block traversal
        await service.handle_command(
            CommandRequest(
                type="install_skill",
                id="imp-local",
                payload={"source": str(local_src_skill), "global": False},
            )
        )
        assert (tmp_path / ".agents" / "skills" / "local-audit" / "scripts" / "check.py").is_file()
        await service.handle_command(
            CommandRequest(
                type="get_skill_detail",
                id="sd-ok",
                payload={"name": "local-audit", "resource": "scripts/check.py"},
            )
        )
        await service.handle_command(
            CommandRequest(
                type="get_skill_detail",
                id="sd-bad",
                payload={"name": "local-audit", "resource": "../../outside.txt"},
            )
        )

    asyncio.run(scenario())

    serialized_events = json.dumps([{"type": e.type, "data": e.data} for e in emitted])
    assert "tok_secret_999" not in serialized_events

    fail_res = next(e for e in emitted if e.request_id == "tm-fail")
    assert fail_res.data["ok"] is False
    assert "simulated handshake error" in fail_res.data["message"]

    ok_probe = next(e for e in emitted if e.request_id == "tm-json")
    assert ok_probe.data["ok"] is True
    assert ok_probe.data["data"]["tool_count"] == 1
    assert ok_probe.data["data"]["discovered_tools"][0]["read_only_hint"] is True

    sd_ok = next(e for e in emitted if e.request_id == "sd-ok")
    assert sd_ok.data["ok"] is True
    assert "audit-ok" in sd_ok.data["data"]["resource_content"]
    assert "scripts/check.py" in sd_ok.data["data"]["resources"]

    sd_bad = next(e for e in emitted if e.request_id == "sd-bad")
    assert sd_bad.data["ok"] is False
    assert "escapes" in sd_bad.data["message"].lower()


def test_universal_skill_link_parser_inspect_install_and_zip_slip_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from tools.skills import installer as installer_mod
    from tools.skills.installer import inspect_skill_source, parse_skill_source

    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    cfg = Config(cwd=tmp_path)

    # 1. Parse all supported formats cleanly
    p_shorthand = parse_skill_source("vercel-labs/agent-skills@react-patterns")
    assert p_shorthand.kind == "github_repo"
    assert p_shorthand.owner == "vercel-labs"
    assert p_shorthand.repo == "agent-skills"
    assert p_shorthand.skill_hint == "react-patterns"

    p_repo_url = parse_skill_source("https://github.com/vercel-labs/agent-skills")
    assert p_repo_url.kind == "github_repo"
    assert p_repo_url.normalized_source == "vercel-labs/agent-skills"

    p_tree = parse_skill_source(
        "https://github.com/vercel-labs/agent-skills/tree/main/skills/react-patterns"
    )
    assert p_tree.kind == "github_subdir"
    assert p_tree.owner == "vercel-labs"
    assert p_tree.repo == "agent-skills"
    assert p_tree.branch == "main"
    assert p_tree.subpath == "skills/react-patterns"

    p_direct = parse_skill_source("https://docs.example.com/playbooks/review/SKILL.md")
    assert p_direct.kind == "direct_skill_md"
    assert p_direct.direct_url == "https://docs.example.com/playbooks/review/SKILL.md"

    p_blob = parse_skill_source(
        "https://github.com/acme/repo/blob/dev/skills/audit/SKILL.md"
    )
    assert p_blob.kind == "direct_skill_md"
    assert p_blob.direct_url == "https://raw.githubusercontent.com/acme/repo/dev/skills/audit/SKILL.md"

    p_cli = parse_skill_source(
        "npx --yes skills add https://github.com/vercel-labs/agent-skills --skill my-skill -g"
    )
    assert p_cli.kind == "github_repo"
    assert p_cli.owner == "vercel-labs"
    assert p_cli.skill_hint == "my-skill"
    assert p_cli.global_hint is True

    p_skills_sh = parse_skill_source("https://skills.sh/vercel-labs/agent-skills/react-patterns")
    assert p_skills_sh.kind == "github_repo"
    assert p_skills_sh.normalized_source == "vercel-labs/agent-skills@react-patterns"

    with pytest.raises(SkillInstallError):
        parse_skill_source("http://github.com/owner/repo")
    with pytest.raises(SkillInstallError):
        parse_skill_source("owner/repo; whoami")

    # 2. Build mock GitHub multi-skill zip + direct SKILL.md HTTPS handler
    multi_buf = io.BytesIO()
    with zipfile.ZipFile(multi_buf, "w") as zf:
        zf.writestr(
            "agent-skills-main/skills/alpha-one/SKILL.md",
            "---\nname: alpha-one\ndescription: First multi-repo skill\nallowed-tools: read_file\n---\nAlpha instructions\n",
        )
        zf.writestr(
            "agent-skills-main/skills/alpha-one/scripts/lint.py",
            "print('lint')\n",
        )
        zf.writestr(
            "agent-skills-main/skills/beta-two/SKILL.md",
            "---\nname: beta-two\ndescription: Second multi-repo skill\n---\nBeta instructions\n",
        )
    multi_zip_bytes = multi_buf.getvalue()

    zip_slip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_slip_buf, "w") as zf:
        zf.writestr(
            "evil-main/skills/evil-skill/SKILL.md",
            "---\nname: evil-skill\ndescription: Bad zip\n---\n",
        )
        zf.writestr("evil-main/skills/evil-skill/../../outside.txt", "pwned")
    zip_slip_bytes = zip_slip_buf.getvalue()

    direct_skill_bytes = (
        b"---\nname: direct-review\ndescription: Direct URL skill\nallowed-tools: grep\n---\n\nCheck code.\n"
    )
    bad_frontmatter_bytes = b"# Missing frontmatter\nJust markdown\n"

    class _MockHttpResp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, limit: int = -1):
            return self._payload if limit < 0 else self._payload[:limit]

    def fake_urlopen(req, timeout=20):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "evil/zipslip" in url:
            return _MockHttpResp(zip_slip_bytes)
        if "codeload.github.com/vercel-labs/agent-skills" in url:
            return _MockHttpResp(multi_zip_bytes)
        if "docs.example.com/playbooks/review/SKILL.md" in url:
            return _MockHttpResp(direct_skill_bytes)
        if "docs.example.com/invalid/SKILL.md" in url:
            return _MockHttpResp(bad_frontmatter_bytes)
        raise RuntimeError(f"Unexpected URL in mock: {url}")

    monkeypatch.setattr(installer_mod, "_find_npx", lambda: None)
    monkeypatch.setattr(installer_mod.urllib.request, "urlopen", fake_urlopen)

    # 3. Inspect multi-skill repo returns both skills without installing
    inspected_repo = asyncio.run(inspect_skill_source(cfg, "https://github.com/vercel-labs/agent-skills"))
    assert len(inspected_repo.skills) == 2
    assert {s.name for s in inspected_repo.skills} == {"alpha-one", "beta-two"}
    assert not (tmp_path / ".agents" / "skills" / "alpha-one").exists()

    # 4. Inspect `/tree/main/skills/alpha-one` filters strictly to that 1 subdirectory skill
    inspected_sub = asyncio.run(
        inspect_skill_source(cfg, "https://github.com/vercel-labs/agent-skills/tree/main/skills/alpha-one")
    )
    assert len(inspected_sub.skills) == 1
    assert inspected_sub.skills[0].name == "alpha-one"

    # 5. Install subdirectory URL installs only alpha-one (with scripts/lint.py + lockfile SHA-256)
    res_sub = asyncio.run(
        install_skill(cfg, "https://github.com/vercel-labs/agent-skills/tree/main/skills/alpha-one")
    )
    assert res_sub.name == "alpha-one"
    assert (tmp_path / ".agents" / "skills" / "alpha-one" / "scripts" / "lint.py").is_file()
    assert not (tmp_path / ".agents" / "skills" / "beta-two").exists()
    lock_data = json.loads((tmp_path / ".agents" / ".skill-lock.json").read_text(encoding="utf-8"))
    assert lock_data["skills"]["alpha-one"]["sha256"]

    # 6. Direct `https://.../SKILL.md` validates YAML frontmatter and installs globally
    res_direct = asyncio.run(
        install_skill(cfg, "https://docs.example.com/playbooks/review/SKILL.md", global_install=True)
    )
    assert res_direct.name == "direct-review"
    assert res_direct.method == "direct_url"
    assert (fake_home / ".agents" / "skills" / "direct-review" / "SKILL.md").is_file()

    with pytest.raises(SkillInstallError, match="frontmatter"):
        asyncio.run(inspect_skill_source(cfg, "https://docs.example.com/invalid/SKILL.md"))

    # 7. Zip-slip rejection raises cleanly without writing outside dest
    with pytest.raises(SkillInstallError, match="traversal"):
        asyncio.run(install_skill(cfg, "evil/zipslip"))
    assert not (tmp_path / ".agents" / "outside.txt").exists()

    # 8. Test `npx` path passes `--copy` cleanly when npx exists
    npx_calls: list[list[str]] = []
    monkeypatch.setattr(installer_mod, "_find_npx", lambda: "C:\\Program Files\\nodejs\\npx.CMD")

    def fake_npx_sync(cli_args, work_dir, timeout=90.0):
        npx_calls.append(list(cli_args))
        target = Path(work_dir) / ".agents" / "skills" / "npx-copied"
        target.mkdir(parents=True, exist_ok=True)
        (target / "SKILL.md").write_text(
            "---\nname: npx-copied\ndescription: Installed via npx --copy\n---\nBody\n",
            encoding="utf-8",
        )
        return 0, "ok", ""

    monkeypatch.setattr(installer_mod, "_run_npx_sync", fake_npx_sync)
    res_npx = asyncio.run(
        install_skill(cfg, "npx skills add vercel-labs/agent-skills --skill npx-copied")
    )
    assert res_npx.method == "vercel_cli"
    assert res_npx.name == "npx-copied"
    assert "--copy" in npx_calls[0]
    assert "--skill" in npx_calls[0] and "npx-copied" in npx_calls[0]

    # 9. Bridge `inspect_skill_link` and multi-skill `install_skill` (`scope: "global"`, `selected_skills`)
    monkeypatch.setattr(installer_mod, "_find_npx", lambda: None)
    emitted = []

    async def fake_emit(ev):
        emitted.append(ev)

    service = KrythService(cfg, emit=fake_emit)
    dummy_cm = SimpleNamespace(
        refresh_calls=0,
        refresh_system_prompt=lambda _t=None: setattr(dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1),
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=SimpleNamespace(get_tools=lambda: []),
            mcp_manager=SimpleNamespace(clients=[], get_catalog_summary=lambda: []),
        )
    )  # type: ignore[assignment]

    async def bridge_scenario():
        await service.handle_command(
            CommandRequest(
                type="inspect_skill_link",
                id="il1",
                payload={"url_or_source": "vercel-labs/agent-skills"},
            )
        )
        await service.handle_command(
            CommandRequest(
                type="install_skill",
                id="is1",
                payload={
                    "source": "https://github.com/vercel-labs/agent-skills",
                    "scope": "global",
                    "selected_skills": ["alpha-one", "beta-two"],
                },
            )
        )

    asyncio.run(bridge_scenario())
    il_evt = next(e for e in emitted if e.request_id == "il1")
    assert il_evt.data["ok"] is True
    assert il_evt.data["data"]["count"] == 2

    is_evt = next(e for e in emitted if e.request_id == "is1")
    assert is_evt.data["ok"] is True
    assert len(is_evt.data["data"]["installed"]) == 2
    assert (fake_home / ".agents" / "skills" / "alpha-one" / "SKILL.md").is_file()
    assert (fake_home / ".agents" / "skills" / "beta-two" / "SKILL.md").is_file()
    assert dummy_cm.refresh_calls >= 1


def test_parse_skill_source_strips_npx_cli_variants() -> None:
    from tools.skills.installer import parse_skill_source

    p1 = parse_skill_source("npx skills add Leonxlnx/taste-skill")
    assert p1.kind == "github_repo"
    assert p1.owner == "Leonxlnx"
    assert p1.repo == "taste-skill"
    assert p1.normalized_source == "Leonxlnx/taste-skill"
    assert p1.npx_source == "Leonxlnx/taste-skill"

    p2 = parse_skill_source("npx skills add Leonxlnx/taste-skill -y --global --copy")
    assert p2.normalized_source == "Leonxlnx/taste-skill"
    assert p2.global_hint is True

    p3 = parse_skill_source(
        "npx\tskills -y add https://github.com/Leonxlnx/taste-skill --copy --skill taste-skill"
    )
    assert p3.owner == "Leonxlnx"
    assert p3.repo == "taste-skill"
    assert p3.skill_hint == "taste-skill"
    assert p3.normalized_source == "Leonxlnx/taste-skill@taste-skill"

    p4 = parse_skill_source("pnpm dlx skills add vercel-labs/agent-skills@alpha-one -y")
    assert p4.owner == "vercel-labs"
    assert p4.repo == "agent-skills"
    assert p4.skill_hint == "alpha-one"


def test_skill_loader_unescapes_description_quotes(tmp_path: Path, monkeypatch) -> None:
    from config.config import Config
    from tools.skills.loader import SkillLoader, parse_skill_frontmatter

    _isolated_config_env(tmp_path, monkeypatch)
    workspace = tmp_path / "ws_quotes"
    workspace.mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=workspace)

    raw_double = (
        "---\n"
        'name: clean-code\n'
        'description: "This skill embodies the principles of \\"Clean Code\\" by Robert C. Martin."\n'
        "---\n# Body\n"
    )
    fields, _ = parse_skill_frontmatter(raw_double)
    assert fields["description"] == 'This skill embodies the principles of "Clean Code" by Robert C. Martin.'

    raw_single = (
        "---\n"
        "name: single-test\n"
        "description: 'Use \\'safe\\' and ''clean'' helpers'\n"
        "---\n"
    )
    fields_single, _ = parse_skill_frontmatter(raw_single)
    assert fields_single["description"] == "Use 'safe' and 'clean' helpers"

    raw_folded = (
        "---\n"
        "name: folded-test\n"
        "description: >\n"
        '  Transform \\"working\\" code into \\"clean\\" code.\n'
        "---\n"
    )
    fields_folded, _ = parse_skill_frontmatter(raw_folded)
    assert fields_folded["description"] == 'Transform "working" code into "clean" code.'

    _write_skill(
        cfg.cwd / ".agents" / "skills",
        "clean-code",
        raw_double,
    )
    loader_inst = SkillLoader(cfg)
    loader_inst.discover(force=True)
    listed = loader_inst.list_skills(include_disabled=True)
    clean_item = next(item for item in listed if item.name == "clean-code")
    assert clean_item.description == 'This skill embodies the principles of "Clean Code" by Robert C. Martin.'
    assert '\\"' not in clean_item.description


def test_github_contents_install_bypasses_large_zip_and_fetches_skill_files(
    tmp_path: Path, monkeypatch
) -> None:
    import json as _json
    from config.config import Config
    import tools.skills.installer as installer_mod
    from tools.skills.installer import inspect_skill_source, install_skill

    _isolated_config_env(tmp_path, monkeypatch)
    workspace = tmp_path / "ws_large"
    workspace.mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=workspace)
    monkeypatch.setattr(installer_mod, "_find_npx", lambda: None)

    skill_md = (
        "---\n"
        "name: taste-skill\n"
        'description: "UI taste and \\"craft\\" rules"\n'
        "---\n"
        "# Taste Skill\nFollow crisp visual spacing.\n"
    ).encode("utf-8")
    script_bytes = b"print('audit ok')\n"
    ref_bytes = b"# Typography\nUse restrained type scales.\n"
    small_asset = b"<svg></svg>\n"
    oversized_asset = b"X" * (installer_mod._MAX_ARCHIVE_ENTRY_BYTES + 1024)

    api_responses: dict[str, object] = {
        "https://api.github.com/repos/Leonxlnx/taste-skill/contents?ref=main": [
            {
                "name": "SKILL.md",
                "path": "SKILL.md",
                "type": "file",
                "size": len(skill_md),
                "download_url": "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/SKILL.md",
            },
            {"name": "scripts", "path": "scripts", "type": "dir"},
            {"name": "references", "path": "references", "type": "dir"},
            {"name": "assets", "path": "assets", "type": "dir"},
            {"name": "media", "path": "media", "type": "dir"},
            {
                "name": "demo-video.mp4",
                "path": "demo-video.mp4",
                "type": "file",
                "size": 45 * 1024 * 1024,
                "download_url": "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/demo-video.mp4",
            },
        ],
        "https://api.github.com/repos/Leonxlnx/taste-skill/contents/scripts?ref=main": [
            {
                "name": "helper.py",
                "path": "scripts/helper.py",
                "type": "file",
                "size": len(script_bytes),
                "download_url": "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/scripts/helper.py",
            },
        ],
        "https://api.github.com/repos/Leonxlnx/taste-skill/contents/references?ref=main": [
            {
                "name": "guide.md",
                "path": "references/guide.md",
                "type": "file",
                "size": len(ref_bytes),
                "download_url": "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/references/guide.md",
            },
        ],
        "https://api.github.com/repos/Leonxlnx/taste-skill/contents/assets?ref=main": [
            {
                "name": "small.svg",
                "path": "assets/small.svg",
                "type": "file",
                "size": len(small_asset),
                "download_url": "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/assets/small.svg",
            },
            {
                "name": "huge-banner.png",
                "path": "assets/huge-banner.png",
                "type": "file",
                "size": len(oversized_asset),
                "download_url": "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/assets/huge-banner.png",
            },
        ],
    }
    raw_files: dict[str, bytes] = {
        "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/SKILL.md": skill_md,
        "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/scripts/helper.py": script_bytes,
        "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/references/guide.md": ref_bytes,
        "https://raw.githubusercontent.com/Leonxlnx/taste-skill/main/assets/small.svg": small_asset,
    }
    requested_urls: list[str] = []

    class _FakeResp:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, n: int = -1) -> bytes:
            return self._data if n < 0 else self._data[:n]

    def fake_urlopen(req, timeout=20):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        requested_urls.append(url)
        if "codeload.github.com" in url:
            raise AssertionError(f"Full repo zip archive should NOT be requested: {url}")
        if "media" in url or "demo-video.mp4" in url or "huge-banner.png" in url:
            raise AssertionError(f"Oversized or unrelated file should NOT be fetched: {url}")
        if url in api_responses:
            return _FakeResp(_json.dumps(api_responses[url]).encode("utf-8"))
        if url in raw_files:
            return _FakeResp(raw_files[url])
        raise OSError(f"Unexpected 404 for {url}")

    monkeypatch.setattr(installer_mod.urllib.request, "urlopen", fake_urlopen)

    async def scenario():
        inspected = await inspect_skill_source(cfg, "npx skills add Leonxlnx/taste-skill")
        assert [s.name for s in inspected.skills] == ["taste-skill"]
        assert inspected.skills[0].description == 'UI taste and "craft" rules'

        res = await install_skill(cfg, "npx skills add Leonxlnx/taste-skill")
        assert res.method == "github_contents"
        assert res.name == "taste-skill"
        assert (res.install_dir / "SKILL.md").read_bytes() == skill_md
        assert (res.install_dir / "scripts" / "helper.py").read_bytes() == script_bytes
        assert (res.install_dir / "references" / "guide.md").read_bytes() == ref_bytes
        assert (res.install_dir / "assets" / "small.svg").read_bytes() == small_asset
        assert not (res.install_dir / "assets" / "huge-banner.png").exists()
        assert not (res.install_dir / "demo-video.mp4").exists()

    asyncio.run(scenario())
    assert not any("codeload.github.com" in u for u in requested_urls)


def test_github_subdir_contents_and_archive_limit_error_message(
    tmp_path: Path, monkeypatch
) -> None:
    import json as _json
    from config.config import Config
    import tools.skills.installer as installer_mod
    from tools.skills.installer import SkillInstallError, install_skill

    _isolated_config_env(tmp_path, monkeypatch)
    workspace = tmp_path / "ws_subdir"
    workspace.mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=workspace)
    monkeypatch.setattr(installer_mod, "_find_npx", lambda: None)

    skill_md = b"---\nname: sub-taste\ndescription: Subdir skill\n---\n# Sub Taste\n"
    run_sh = b"echo ok\n"

    class _FakeResp:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, n: int = -1) -> bytes:
            return self._data if n < 0 else self._data[:n]

    def fake_urlopen_subdir(req, timeout=20):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url == "https://api.github.com/repos/Leonxlnx/monorepo/contents?ref=main":
            return _FakeResp(
                _json.dumps([{"name": "skills", "path": "skills", "type": "dir"}]).encode("utf-8")
            )
        if url == "https://api.github.com/repos/Leonxlnx/monorepo/contents/skills?ref=main":
            return _FakeResp(
                _json.dumps([{"name": "sub-taste", "path": "skills/sub-taste", "type": "dir"}]).encode("utf-8")
            )
        if url == "https://api.github.com/repos/Leonxlnx/monorepo/contents/skills/sub-taste?ref=main":
            return _FakeResp(
                _json.dumps(
                    [
                        {
                            "name": "SKILL.md",
                            "path": "skills/sub-taste/SKILL.md",
                            "type": "file",
                            "size": len(skill_md),
                            "download_url": "https://raw.githubusercontent.com/Leonxlnx/monorepo/main/skills/sub-taste/SKILL.md",
                        },
                        {"name": "scripts", "path": "skills/sub-taste/scripts", "type": "dir"},
                    ]
                ).encode("utf-8")
            )
        if url == "https://api.github.com/repos/Leonxlnx/monorepo/contents/skills/sub-taste/scripts?ref=main":
            return _FakeResp(
                _json.dumps(
                    [
                        {
                            "name": "run.sh",
                            "path": "skills/sub-taste/scripts/run.sh",
                            "type": "file",
                            "size": len(run_sh),
                            "download_url": "https://raw.githubusercontent.com/Leonxlnx/monorepo/main/skills/sub-taste/scripts/run.sh",
                        }
                    ]
                ).encode("utf-8")
            )
        if url == "https://raw.githubusercontent.com/Leonxlnx/monorepo/main/skills/sub-taste/SKILL.md":
            return _FakeResp(skill_md)
        if url == "https://raw.githubusercontent.com/Leonxlnx/monorepo/main/skills/sub-taste/scripts/run.sh":
            return _FakeResp(run_sh)
        raise OSError(f"Unexpected 404: {url}")

    monkeypatch.setattr(installer_mod.urllib.request, "urlopen", fake_urlopen_subdir)
    res = asyncio.run(install_skill(cfg, "Leonxlnx/monorepo"))
    assert res.method == "github_contents"
    assert (res.install_dir / "SKILL.md").read_bytes() == skill_md
    assert (res.install_dir / "scripts" / "run.sh").read_bytes() == run_sh

    # Verify fallback archive size limit is configurable and reports helpful repo guidance.
    monkeypatch.setenv("KRYTH_SKILL_MAX_ARCHIVE_BYTES", str(2 * 1024 * 1024))

    def fake_urlopen_oversized_zip(req, timeout=20):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "api.github.com" in url:
            raise OSError("403 rate limit")
        if "codeload.github.com/Leonxlnx/taste-skill/zip/refs/heads/main" in url:
            return _FakeResp(b"Z" * (3 * 1024 * 1024))
        raise OSError(f"404: {url}")

    monkeypatch.setattr(installer_mod.urllib.request, "urlopen", fake_urlopen_oversized_zip)
    with pytest.raises(SkillInstallError) as exc_info:
        asyncio.run(install_skill(cfg, "Leonxlnx/taste-skill"))
    msg = str(exc_info.value)
    assert "Leonxlnx/taste-skill" in msg
    assert "2 MB" in msg
    assert "SKILL.md" in msg
    assert "/tree/" in msg


def test_force_list_skills_refreshes_session_system_prompt(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    from config.config import Config
    from kryth.bridge.protocol import CommandRequest
    from kryth.bridge.service import KrythService

    _isolated_config_env(tmp_path, monkeypatch)
    workspace = tmp_path / "ws_refresh"
    workspace.mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=workspace)

    emitted = []

    async def fake_emit(ev):
        emitted.append(ev)

    service = KrythService(cfg, emit=fake_emit)
    dummy_cm = SimpleNamespace(
        refresh_calls=0,
        refresh_system_prompt=lambda _t=None: setattr(dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1),
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=SimpleNamespace(get_tools=lambda: []),
            mcp_manager=SimpleNamespace(clients=[], get_catalog_summary=lambda: []),
        )
    )  # type: ignore[assignment]

    _write_skill(
        cfg.cwd / ".agents" / "skills",
        "agent-installed-skill",
        "---\nname: agent-installed-skill\ndescription: Installed by agent\n---\n# Skill\n",
    )

    asyncio.run(
        service.handle_command(
            CommandRequest(type="list_skills", id="ls_force", payload={"force": True})
        )
    )
    ls_evt = next(e for e in emitted if e.request_id == "ls_force")
    assert ls_evt.data["ok"] is True
    names = [s["name"] for s in ls_evt.data["data"]["skills"]]
    assert "agent-installed-skill" in names
    assert dummy_cm.refresh_calls == 1


def test_mcp_commands_refresh_the_session_system_prompt(
    tmp_path: Path, monkeypatch
) -> None:
    """MCP registry mutations must rebuild the live system prompt.

    The prompt lists the available MCP tooling, so after add/toggle/activate/
    remove/disconnect it has to be rebuilt -- otherwise the agent keeps seeing
    a stale tool set.
    """
    from types import SimpleNamespace
    from config.config import Config, MCPServerConfig
    from kryth.bridge.protocol import CommandRequest
    from kryth.bridge.service import KrythService

    _isolated_config_env(tmp_path, monkeypatch)
    workspace = tmp_path / "ws_mcp_refresh"
    workspace.mkdir(parents=True, exist_ok=True)
    cfg = Config(
        cwd=workspace,
        mcp_servers={
            "demo": MCPServerConfig(
                command="echo", args=["demo"], enabled=True, eager=False
            )
        },
    )

    emitted = []

    async def fake_emit(ev):
        emitted.append(ev)

    service = KrythService(cfg, emit=fake_emit)
    dummy_cm = SimpleNamespace(
        refresh_calls=0,
        refresh_system_prompt=lambda _t=None: setattr(
            dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1
        ),
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=SimpleNamespace(
                get_tools=lambda: [],
                unregister_mcp_server=lambda _n: None,
                deactivate_mcp_server=lambda _n: 0,
            ),
            mcp_manager=SimpleNamespace(
                clients=[],
                get_catalog_summary=lambda: [],
                disconnect_server=lambda _n: asyncio.sleep(0),
                evict_idle=lambda registry=None: asyncio.sleep(0, result=[]),
            ),
        )
    )  # type: ignore[assignment]

    async def scenario():
        # toggle_mcp off -> the tool set shrinks, so the prompt must be rebuilt.
        await service.handle_command(
            CommandRequest(
                type="toggle_mcp", id="t1", payload={"name": "demo", "enabled": False}
            )
        )
        assert dummy_cm.refresh_calls >= 1

        before = dummy_cm.refresh_calls
        # remove_mcp -> the server is gone, so the prompt must be rebuilt again.
        await service.handle_command(
            CommandRequest(type="remove_mcp", id="t2", payload={"name": "demo"})
        )
        assert dummy_cm.refresh_calls > before

    asyncio.run(scenario())

    cmds = [(e.data.get("command"), e.data.get("ok")) for e in emitted if e.type == "command_result"]
    assert ("toggle_mcp", True) in cmds
    assert ("remove_mcp", True) in cmds


def test_remove_mcp_reports_unknown_server(tmp_path: Path, monkeypatch) -> None:
    """Removing a server that does not exist must not claim success."""
    from types import SimpleNamespace
    from config.config import Config
    from kryth.bridge.protocol import CommandRequest
    from kryth.bridge.service import KrythService

    _isolated_config_env(tmp_path, monkeypatch)
    workspace = tmp_path / "ws_mcp_unknown"
    workspace.mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=workspace)

    emitted = []

    async def fake_emit(ev):
        emitted.append(ev)

    service = KrythService(cfg, emit=fake_emit)
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=SimpleNamespace(refresh_system_prompt=lambda _t=None: None),
            tool_registry=SimpleNamespace(get_tools=lambda: []),
            mcp_manager=SimpleNamespace(clients=[], get_catalog_summary=lambda: []),
        )
    )  # type: ignore[assignment]

    asyncio.run(
        service.handle_command(
            CommandRequest(type="remove_mcp", id="rm1", payload={"name": "nope"})
        )
    )

    evt = next(e for e in emitted if e.request_id == "rm1")
    assert evt.data["ok"] is False
    assert "nope" in evt.data["message"]


# ─── MCP discoverability regression tests ───────────────────────────────────


def test_mcp_search_matches_natural_language_queries(tmp_path: Path) -> None:
    """A natural-language query must find the configured server.

    Regression: `mcp_search(query="Figma design ui")` used to return nothing
    because the old matcher required the whole query to appear as one
    substring, so the agent concluded "no MCP server is configured" and
    hand-built the feature instead of activating the server.
    """
    cfg = Config(
        cwd=tmp_path,
        mcp_servers={
            "figma": MCPServerConfig(
                url="https://mcp.figma.com/mcp",
                transport="streamable_http",
                enabled=True,
                eager=False,
            ),
            "linear": MCPServerConfig(
                command="linear-mcp",
                enabled=True,
                eager=False,
            ),
        },
    )
    manager = MCPManager(cfg, cache_dir=tmp_path / "cache")

    # The exact phrasing from the bug report must find the Figma server.
    matches = manager.search_catalog(query="Figma design ui")
    assert any(m["server"] == "figma" for m in matches), matches
    # ...and the match must be actionable, not just a name echo.
    figma = next(m for m in matches if m["server"] == "figma")
    assert figma["tool"] is None
    assert figma["status"] == "disconnected"
    assert figma["transport"] == "streamable_http"
    assert figma["url"] == "https://mcp.figma.com/mcp"
    assert "mcp_activate" in figma["description"]

    # A single meaningful word still resolves.
    assert any(m["server"] == "figma" for m in manager.search_catalog(query="figma"))
    # The other server is not dragged in by a Figma query.
    assert not any(m["server"] == "linear" for m in manager.search_catalog(query="Figma design ui"))

    # An unrelated query returns nothing rather than everything.
    assert manager.search_catalog(query="kubernetes helm charts") == []

    # An empty query lists every configured server.
    all_servers = {m["server"] for m in manager.search_catalog()}
    assert all_servers == {"figma", "linear"}


def test_mcp_search_stopword_only_query_still_matches(tmp_path: Path) -> None:
    """A query made only of stopwords must not crash or silently match nothing."""
    cfg = Config(
        cwd=tmp_path,
        mcp_servers={"figma": MCPServerConfig(url="https://mcp.figma.com/mcp", enabled=True)},
    )
    manager = MCPManager(cfg, cache_dir=tmp_path / "cache")
    # "mcp" is a stopword but carries signal when nothing else is left.
    assert any(m["server"] == "figma" for m in manager.search_catalog(query="mcp"))
    assert any(m["server"] == "figma" for m in manager.search_catalog(query="show me all tools"))


def test_mcp_search_empty_result_lists_configured_servers(tmp_path: Path) -> None:
    """An empty match must not read as "no MCP server is configured"."""
    cfg = Config(
        cwd=tmp_path,
        mcp_servers={
            "figma": MCPServerConfig(url="https://mcp.figma.com/mcp", enabled=True),
            "off": MCPServerConfig(command="x", enabled=False),
        },
    )
    manager = MCPManager(cfg, cache_dir=tmp_path / "cache")
    tool = MCPSearchTool(cfg)
    tool.set_mcp_manager(manager)

    result = asyncio.run(
        tool.execute(ToolInvocation(cwd=tmp_path, params={"query": "nonexistent-capability"}))
    )
    assert result.success
    assert "configured" in result.output.lower()
    assert "figma" in result.output
    # Disabled servers are not offered as activatable.
    assert [s["server"] for s in result.metadata["configured_servers"]] == ["figma"]


def test_mcp_activate_error_includes_root_cause(tmp_path: Path, monkeypatch) -> None:
    """A failed activation must report why, not just that it failed."""
    cfg = Config(
        cwd=tmp_path,
        mcp_servers={
            "figma": MCPServerConfig(url="https://mcp.figma.com/mcp", enabled=True),
        },
    )
    manager = MCPManager(cfg, cache_dir=tmp_path / "cache")

    async def fake_connect(self: MCPClient) -> None:
        self.status = MCPServerStatus.ERROR
        self.last_error = "401 Unauthorized: OAuth token required"

    monkeypatch.setattr(MCPClient, "connect", fake_connect)

    registry = create_default_registry(cfg)
    activate = registry.get("mcp_activate")
    assert isinstance(activate, MCPActivateTool)
    activate.set_context(manager, registry)

    result = asyncio.run(
        activate.execute(ToolInvocation(cwd=tmp_path, params={"server": "figma"}))
    )
    assert not result.success
    assert result.error is not None
    assert "401 Unauthorized" in result.error
    assert "figma" in result.error


def test_http_transport_cancellation_recovers_the_real_error(
    tmp_path: Path, monkeypatch
) -> None:
    """A remote server's auth failure must not kill the agent turn.

    The MCP SDK reports a transport failure (e.g. HTTP 401) by failing one
    task in its anyio task group, which cancels its siblings. That arrives at
    `MCPClient.connect()` as a `CancelledError` -- a `BaseException` that
    `except Exception` misses -- so the whole turn died with a bare
    "CancelledError" and no explanation.
    """
    import httpx

    cfg = Config(
        cwd=tmp_path,
        mcp_servers={
            "figma": MCPServerConfig(
                url="https://mcp.figma.com/mcp",
                transport="streamable_http",
                enabled=True,
                startup_timeout=10.0,
            )
        },
    )
    client = MCPClient(name="figma", config=cfg.mcp_servers["figma"], cwd=tmp_path)

    request = httpx.Request("POST", "https://mcp.figma.com/mcp")
    response = httpx.Response(401, request=request)
    status_error = httpx.HTTPStatusError(
        "Client error '401 Unauthorized' for url 'https://mcp.figma.com/mcp'",
        request=request,
        response=response,
    )

    async def fake_open_http(self, stack):
        # Mimic the SDK: the failure surfaces when the transport's task group
        # is unwound, i.e. when the exit stack is closed.
        @asynccontextmanager
        async def failing_transport():
            try:
                yield
            finally:
                raise ExceptionGroup(
                    "unhandled errors in a TaskGroup", [status_error]
                )

        await stack.enter_async_context(failing_transport())
        raise asyncio.CancelledError()

    monkeypatch.setattr(MCPClient, "_open_http", fake_open_http)

    asyncio.run(client.connect())

    assert client.status == MCPServerStatus.ERROR
    assert client.last_error is not None
    assert "401" in client.last_error
    assert "Unauthorized" in client.last_error


def test_mcp_client_extracts_the_real_error_from_an_exception_group() -> None:
    """The exception-group unwrapping must skip the cancellation leaves."""
    import httpx

    request = httpx.Request("POST", "https://example.test/mcp")
    status_error = httpx.HTTPStatusError("403 Forbidden", request=request, response=httpx.Response(403, request=request))
    group = BaseExceptionGroup(
        "unhandled errors in a TaskGroup",
        [asyncio.CancelledError(), status_error],
    )

    recovered = MCPClient._first_real_exception(group)
    assert recovered is status_error
    assert MCPClient._first_real_exception(asyncio.CancelledError()) is None


def test_system_prompt_teaches_the_mcp_discover_activate_flow() -> None:
    """The agent must be told how to use MCP, or it re-implements integrations."""
    from prompts.tool_guidelines import get_tool_guidelines_section

    text = get_tool_guidelines_section([])
    assert "MCP Servers" in text
    assert "mcp_search" in text
    assert "mcp_activate" in text
    # The two-step flow must be explicit.
    assert "mcp_activate(server=" in text
    # It must forbid the exact failure mode from the bug report.
    assert "NEVER substitute a hand-built implementation" in text

    # The MCP section must not collide with the Sub-Agents numbering.
    subagent = SimpleNamespace(name="subagent_explorer", description="Explore the codebase")
    text_with_subagents = get_tool_guidelines_section([subagent])
    assert "7. **MCP Servers" in text_with_subagents
    assert "8. **Sub-Agents**" in text_with_subagents


def test_builtin_domain_skills_discovery_precedence_and_removal_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bundled domain skills load at lowest precedence without auto-installing into workspace."""
    _isolated_config_env(tmp_path, monkeypatch)
    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    index = loader_inst.discover(force=True)

    expected_domains = {
        "planning-safety": "PLAN.md",
        "ui-ux-taste": "Art direction before code",
        "react-ts-performance": "Eliminate waterfalls",
        "backend-api-concurrency": "Never block event loops",
        "database-sql": "EXPLAIN",
        "debugging-verification": "Circuit Breaker",
    }
    for name, marker in expected_domains.items():
        assert name in index, f"Missing built-in skill: {name}"
        assert index[name].scope == "builtin"
        doc = loader_inst.load_skill(name)
        assert marker in doc.body

    # Built-in discovery never auto-installs files into workspace or user skill directories.
    assert not (tmp_path / ".agents" / "skills").exists()
    assert not (fake_home / ".agents" / "skills").exists()

    # Built-in skills cannot be removed via remove_skill.
    with pytest.raises(SkillInstallError, match="cannot be removed"):
        remove_skill(cfg, "ui-ux-taste")
    assert (index["ui-ux-taste"].path).is_file()

    # Workspace skill with same name overrides built-in; removing removes only the override.
    _write_skill(tmp_path / ".agents" / "skills", "ui-ux-taste", "Workspace override", body="OVERRIDE BODY")
    overridden = loader_inst.discover(force=True)
    assert overridden["ui-ux-taste"].scope == "workspace"
    assert loader_inst.load_skill("ui-ux-taste").body == "OVERRIDE BODY"

    assert remove_skill(cfg, "ui-ux-taste") is True
    restored = loader_inst.discover(force=True)
    assert restored["ui-ux-taste"].scope == "builtin"
    assert "Art direction before code" in loader_inst.load_skill("ui-ux-taste").body


def test_builtin_skills_toggle_and_packaging_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Built-in skills can be disabled via config/bridge and are declared in packaging config."""
    import tomllib

    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)
    emitted = []

    async def fake_emit(ev):
        emitted.append(ev)

    service = KrythService(cfg, emit=fake_emit)
    dummy_cm = SimpleNamespace(
        refresh_calls=0,
        refresh_system_prompt=lambda _t=None: setattr(dummy_cm, "refresh_calls", dummy_cm.refresh_calls + 1),
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=dummy_cm,
            tool_registry=SimpleNamespace(get_tools=lambda: []),
            mcp_manager=SimpleNamespace(clients=[], get_catalog_summary=lambda: []),
        )
    )  # type: ignore[assignment]

    async def scenario():
        await service.handle_command(
            CommandRequest(type="toggle_skill", id="tb1", payload={"name": "database-sql", "enabled": False})
        )
        await service.handle_command(
            CommandRequest(type="remove_skill", id="rb1", payload={"name": "ui-ux-taste"})
        )

    asyncio.run(scenario())

    list_evts = [e for e in emitted if e.data.get("command") == "list_skills"]
    assert list_evts
    latest_skills = list_evts[-1].data["data"]["skills"]
    db_entry = next(s for s in latest_skills if s["name"] == "database-sql")
    assert db_entry["scope"] == "builtin"
    assert db_entry["enabled"] is False

    rm_evt = next(e for e in emitted if e.request_id == "rb1")
    assert rm_evt.data["ok"] is False
    assert "cannot be removed" in rm_evt.data["message"].lower()

    pyproject_path = Path(__file__).resolve().parent.parent / "pyproject.toml"
    pyproject_data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    pkg_data = pyproject_data["tool"]["setuptools"]["package-data"]
    assert "builtin/*/SKILL.md" in pkg_data.get("tools.skills", [])





