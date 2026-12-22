"""Comprehensive unit and integration tests for MCP OAuth 2.1, PKCE, DCR, token refresh, and guided auth."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from config.config import Config, MCPServerConfig
from kryth.bridge.protocol import BridgeEvent, CommandRequest
from kryth.bridge.service import KrythService
from tools.base import ToolInvocation
from tools.mcp.auth import (
    KRYTHOAuthHttpAuth,
    MCPOAuthManager,
    MCPOAuthMetadata,
    MCPAuthRequiredError,
    MCPTokenStore,
    discover_oauth_metadata,
    generate_pkce_pair,
    parse_www_authenticate,
)
from tools.mcp.client import MCPClient, MCPServerStatus
from tools.mcp.lazy_tools import MCPActivateTool
from tools.mcp.manager import MCPManager
from tools.registry import create_default_registry


# ---------------------------------------------------------------------------
# Minimal local loopback HTTP server helper for deterministic OAuth/MCP tests
# ---------------------------------------------------------------------------


class _LoopbackHTTPServer:
    """Asyncio HTTP/1.1 loopback server bound to 127.0.0.1:0."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def __aenter__(self) -> "_LoopbackHTTPServer":
        self._server = await asyncio.start_server(self._handle_conn, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = int(sock.getsockname()[1])
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_conn(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        except Exception:
            writer.close()
            return

        head_text = raw_head.decode("utf-8", errors="replace")
        lines = head_text.split("\r\n")
        request_line = lines[0]
        parts = request_line.split(" ", 2)
        if len(parts) < 2:
            writer.close()
            return
        method, target = parts[0].upper(), parts[1]

        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        content_length = int(headers.get("content-length", "0") or 0)
        body = b""
        if content_length > 0:
            body = await asyncio.wait_for(reader.readexactly(content_length), timeout=5.0)

        status, resp_headers, resp_body = await self._handler(method, target, headers, body)
        reason = {
            200: "OK",
            201: "Created",
            400: "Bad Request",
            401: "Unauthorized",
            404: "Not Found",
            500: "Internal Server Error",
        }.get(status, "OK")
        if isinstance(resp_body, (dict, list)):
            payload = json.dumps(resp_body).encode("utf-8")
            resp_headers = {"Content-Type": "application/json", **resp_headers}
        elif isinstance(resp_body, str):
            payload = resp_body.encode("utf-8")
            resp_headers = {"Content-Type": "text/plain; charset=utf-8", **resp_headers}
        else:
            payload = resp_body

        final_headers = {
            "Content-Length": str(len(payload)),
            "Connection": "close",
            **resp_headers,
        }
        head_bytes = (
            f"HTTP/1.1 {status} {reason}\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in final_headers.items())
            + "\r\n"
        ).encode("utf-8")
        writer.write(head_bytes + payload)
        await writer.drain()
        writer.close()


# ---------------------------------------------------------------------------
# 1. WWW-Authenticate parsing, PKCE, and metadata discovery
# ---------------------------------------------------------------------------


def test_parse_www_authenticate_and_pkce_pair() -> None:
    parsed = parse_www_authenticate(
        'Bearer realm="Figma MCP", '
        'resource_metadata="https://mcp.figma.com/.well-known/oauth-protected-resource", '
        'scope="mcp:tools mcp:read"'
    )
    assert parsed["realm"] == "Figma MCP"
    assert (
        parsed["resource_metadata"]
        == "https://mcp.figma.com/.well-known/oauth-protected-resource"
    )
    assert parsed["scope"] == "mcp:tools mcp:read"

    verifier, challenge = generate_pkce_pair()
    assert 43 <= len(verifier) <= 128
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert challenge == expected_challenge


@pytest.mark.asyncio
async def test_discover_oauth_metadata_via_www_authenticate_and_well_known() -> None:
    calls: list[str] = []

    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        calls.append(target)
        if target in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ):
            return (
                200,
                {},
                {
                    "resource": f"http://127.0.0.1:{server.port}/mcp",
                    "authorization_servers": [f"http://127.0.0.1:{server.port}/auth"],
                    "scopes_supported": ["mcp:read", "mcp:write"],
                },
            )
        if target in (
            "/.well-known/oauth-authorization-server/auth",
            "/auth/.well-known/oauth-authorization-server",
            "/auth/.well-known/openid-configuration",
            "/.well-known/oauth-authorization-server",
        ):
            return (
                200,
                {},
                {
                    "issuer": f"http://127.0.0.1:{server.port}/auth",
                    "authorization_endpoint": f"http://127.0.0.1:{server.port}/authorize",
                    "token_endpoint": f"http://127.0.0.1:{server.port}/token",
                    "registration_endpoint": f"http://127.0.0.1:{server.port}/register",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        return 404, {}, {"error": "not found"}

    async with _LoopbackHTTPServer(handler) as server:
        # Case A: WWW-Authenticate points explicitly at PRM URL
        meta_a = await discover_oauth_metadata(
            f"{server.base_url}/mcp",
            www_authenticate=(
                f'Bearer realm="mcp", '
                f'resource_metadata="{server.base_url}/.well-known/oauth-protected-resource"'
            ),
        )
        assert meta_a is not None, f"discovery calls={calls}"
        assert meta_a.authorization_endpoint == f"{server.base_url}/authorize"
        assert meta_a.token_endpoint == f"{server.base_url}/token"
        assert meta_a.registration_endpoint == f"{server.base_url}/register"
        assert "mcp:read" in meta_a.scopes_supported

        # Case B: Fallback discovery without WWW-Authenticate header
        meta_b = await discover_oauth_metadata(f"{server.base_url}/mcp")
        assert meta_b is not None
        assert meta_b.token_endpoint == f"{server.base_url}/token"


@pytest.mark.asyncio
async def test_discover_oauth_metadata_returns_none_for_bearer_only_server() -> None:
    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        return 404, {}, {"error": "not found"}

    async with _LoopbackHTTPServer(handler) as server:
        meta = await discover_oauth_metadata(
            f"{server.base_url}/mcp",
            www_authenticate='Bearer realm="api-key"',
        )
        assert meta is None


# ---------------------------------------------------------------------------
# 2. Full PKCE + Dynamic Client Registration + Local Callback + Token Store
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_oauth_pkce_dcr_local_callback_and_token_persistence(
    tmp_path: Path,
) -> None:
    import httpx

    dcr_calls: list[dict[str, Any]] = []
    issued_code = "code-xyz-999"
    captured: dict[str, str] = {}

    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        if target == "/register" and method == "POST":
            payload = json.loads(body.decode("utf-8"))
            dcr_calls.append(payload)
            return (
                201,
                {},
                {
                    "client_id": "dyn-client-123",
                    "client_secret": "dyn-secret-xyz",
                },
            )
        if target == "/token" and method == "POST":
            form = parse_qs(body.decode("utf-8"))
            grant_type = form.get("grant_type", [""])[0]
            if grant_type == "authorization_code":
                assert form["code"] == [issued_code]
                assert form["client_id"] == ["dyn-client-123"]
                verifier = form["code_verifier"][0]
                expected_challenge = (
                    base64.urlsafe_b64encode(
                        hashlib.sha256(verifier.encode("ascii")).digest()
                    )
                    .rstrip(b"=")
                    .decode("ascii")
                )
                assert expected_challenge == captured["code_challenge"]
                return (
                    200,
                    {},
                    {
                        "access_token": "access-initial-1",
                        "refresh_token": "refresh-initial-1",
                        "expires_in": 3600,
                        "token_type": "Bearer",
                        "scope": "mcp:tools",
                    },
                )
        return 404, {}, {"error": "not found"}

    async with _LoopbackHTTPServer(handler) as server:
        token_path = tmp_path / "mcp_tokens.json"
        store = MCPTokenStore(path=token_path)
        manager = MCPOAuthManager(token_store=store)
        metadata = MCPOAuthMetadata(
            issuer=server.base_url,
            authorization_endpoint=f"{server.base_url}/authorize",
            token_endpoint=f"{server.base_url}/token",
            registration_endpoint=f"{server.base_url}/register",
            scopes_supported=["mcp:tools"],
            code_challenge_methods_supported=["S256"],
        )

        # 1) Bad state must fail loudly with HTTP 400 and RuntimeError in complete_oauth_attempt
        bad_attempt = await manager.start_oauth_flow(
            "figma-bad-state",
            f"{server.base_url}/mcp",
            metadata,
            callback_timeout=10.0,
        )
        async with httpx.AsyncClient() as client:
            bad_resp = await client.get(
                bad_attempt.redirect_uri,
                params={"code": issued_code, "state": "wrong-state"},
            )
            assert bad_resp.status_code == 400
        with pytest.raises(RuntimeError, match="state"):
            await manager.complete_oauth_attempt(bad_attempt, callback_timeout=5.0)

        # 2) Valid PKCE + DCR + state + HTML confirmation page
        dcr_before_figma = len(dcr_calls)
        attempt = await manager.start_oauth_flow(
            "figma",
            f"{server.base_url}/mcp",
            metadata,
            callback_timeout=10.0,
        )
        assert len(dcr_calls) == dcr_before_figma + 1
        assert attempt.redirect_uri.startswith("http://127.0.0.1:")
        assert attempt.redirect_uri.endswith("/callback")
        assert dcr_calls[-1]["redirect_uris"] == [attempt.redirect_uri]

        qs = parse_qs(urlparse(attempt.auth_url).query)
        assert qs["response_type"] == ["code"]
        assert qs["client_id"] == ["dyn-client-123"]
        assert qs["code_challenge_method"] == ["S256"]
        assert qs["redirect_uri"] == [attempt.redirect_uri]
        state = qs["state"][0]
        captured["code_challenge"] = qs["code_challenge"][0]

        async with httpx.AsyncClient() as client:
            ok_resp = await client.get(
                attempt.redirect_uri,
                params={"code": issued_code, "state": state},
            )
            assert ok_resp.status_code == 200
            assert "Authorized!" in ok_resp.text
            assert "You can close this tab and return to KRYTH." in ok_resp.text

        record = await manager.complete_oauth_attempt(attempt, callback_timeout=5.0)
        assert record["access_token"] == "access-initial-1"
        assert token_path.exists()

        # Public status never leaks secrets
        public = store.public_status("figma")
        assert public["authenticated"] is True
        assert public["auth_type"] == "oauth"
        serialized_public = json.dumps(public)
        assert "access-initial-1" not in serialized_public
        assert "refresh-initial-1" not in serialized_public
        assert "dyn-secret-xyz" not in serialized_public

        header = await manager.get_auth_header("figma")
        assert header == ("Authorization", "Bearer access-initial-1")

        # Subsequent DCR call reuses cached client_id instead of calling /register again
        cid_again, _ = await manager.register_client(
            "figma", f"{server.base_url}/mcp", metadata, attempt.redirect_uri
        )
        assert cid_again == "dyn-client-123"
        assert len(dcr_calls) == dcr_before_figma + 1


# ---------------------------------------------------------------------------
# 3. Token refresh (proactive pre-expiry + reactive HTTP 401 via KRYTHOAuthHttpAuth)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_oauth_token_refresh_proactive_and_on_401(tmp_path: Path) -> None:
    import httpx

    refresh_count = 0

    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        nonlocal refresh_count
        if target == "/token" and method == "POST":
            refresh_count += 1
            return (
                200,
                {},
                {
                    "access_token": f"access-refreshed-{refresh_count}",
                    "refresh_token": f"refresh-{refresh_count}",
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        if target == "/mcp":
            auth = headers.get("authorization", "")
            if auth == "Bearer access-refreshed-2":
                return 200, {}, {"ok": True}
            return 401, {"WWW-Authenticate": 'Bearer error="invalid_token"'}, {"error": "expired"}
        return 404, {}, {}

    async with _LoopbackHTTPServer(handler) as server:
        store = MCPTokenStore(path=tmp_path / "mcp_tokens.json")
        store.set(
            "figma",
            {
                "auth_type": "oauth",
                "server_url": f"{server.base_url}/mcp",
                "token_endpoint": f"{server.base_url}/token",
                "client_id": "dyn-client",
                "access_token": "access-stale",
                "refresh_token": "refresh-0",
                "token_type": "Bearer",
                "expires_at": 1.0,
            },
        )
        manager = MCPOAuthManager(token_store=store)

        header = await manager.get_auth_header("figma")
        assert header == ("Authorization", "Bearer access-refreshed-1")
        assert refresh_count == 1

        async with httpx.AsyncClient(auth=KRYTHOAuthHttpAuth("figma", manager)) as client:
            resp = await client.get(f"{server.base_url}/mcp")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}
        assert refresh_count == 2


# ---------------------------------------------------------------------------
# 4. Bearer token fallback, cancellation, and logout
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_save_bearer_token_logout_and_cancel_attempt(tmp_path: Path) -> None:
    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        if target == "/register":
            return 201, {}, {"client_id": "cid-cancel"}
        return 404, {}, {}

    async with _LoopbackHTTPServer(handler) as server:
        store = MCPTokenStore(path=tmp_path / "mcp_tokens.json")
        manager = MCPOAuthManager(token_store=store)

        manager.save_bearer_token(
            "github", "ghp_super_secret_123", server_url="https://api.github.com/mcp"
        )
        assert await manager.get_auth_header("github") == (
            "Authorization",
            "Bearer ghp_super_secret_123",
        )
        pub = store.public_status("github")
        assert pub["authenticated"] is True
        assert pub["auth_type"] == "bearer"
        assert "ghp_super_secret_123" not in json.dumps(pub)

        assert manager.logout("github") is True
        assert await manager.get_auth_header("github") is None
        assert store.has_credentials("github") is False

        metadata = MCPOAuthMetadata(
            issuer=server.base_url,
            authorization_endpoint=f"{server.base_url}/authorize",
            token_endpoint=f"{server.base_url}/token",
            registration_endpoint=f"{server.base_url}/register",
        )
        attempt = await manager.start_oauth_flow(
            "figma", f"{server.base_url}/mcp", metadata, callback_timeout=30.0
        )
        cancelled = await manager.cancel_attempt("figma")
        assert cancelled is True
        with pytest.raises((asyncio.CancelledError, MCPAuthRequiredError, RuntimeError)):
            await manager.complete_oauth_attempt(attempt, callback_timeout=1.0)


# ---------------------------------------------------------------------------
# 5. MCPClient 401 detection & MCPManager.activate_server_tools raising MCPAuthRequiredError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_client_401_detection_and_manager_raises_auth_required(
    tmp_path: Path,
) -> None:
    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        return (
            401,
            {
                "WWW-Authenticate": 'Bearer realm="figma", resource_metadata="http://127.0.0.1/prm"'
            },
            {"error": "unauthorized"},
        )

    async with _LoopbackHTTPServer(handler) as server:
        store = MCPTokenStore(path=tmp_path / "mcp_tokens.json")
        auth_manager = MCPOAuthManager(token_store=store)
        server_cfg = MCPServerConfig(
            transport="streamable_http",
            url=f"{server.base_url}/mcp",
            enabled=True,
        )
        client = MCPClient(
            name="figma",
            config=server_cfg,
            cwd=tmp_path,
            auth_manager=auth_manager,
        )
        await client.connect()
        assert client.status == MCPServerStatus.ERROR
        assert client.last_error is not None and "401" in client.last_error
        assert client.auth_required is True
        assert "resource_metadata" in (client.last_www_authenticate or "")

        cfg = Config(cwd=tmp_path, mcp_servers={"figma": server_cfg})
        mgr = MCPManager(cfg, cache_dir=tmp_path / "cache", auth_manager=auth_manager)
        mgr._clients["figma"] = client
        with pytest.raises(MCPAuthRequiredError) as exc_info:
            await mgr.activate_server_tools("figma", create_default_registry(cfg))
        assert exc_info.value.server_name == "figma"


# ---------------------------------------------------------------------------
# 6. Mid-chat MCPActivateTool suspension + automatic retry upon completion
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_activate_tool_mid_chat_401_suspends_and_retries(
    tmp_path: Path,
) -> None:
    cfg = Config(cwd=tmp_path)
    registry = create_default_registry(cfg)
    tool = MCPActivateTool(cfg)

    class _FakeActivatedTool:
        def __init__(self, name: str, description: str, read_only_hint: bool = True) -> None:
            self.name = name
            self.description = description
            self.read_only_hint = read_only_hint
            self.destructive_hint = False

    class _FakeMCPManager:
        def __init__(self) -> None:
            self.calls = 0

        async def activate_server_tools(
            self, server: str, _registry: Any, tool_names: Any = None
        ):
            self.calls += 1
            if self.calls == 1:
                raise MCPAuthRequiredError(
                    server,
                    server_url="https://mcp.figma.com/mcp",
                    auth_type="oauth",
                )
            tool_objs = [
                _FakeActivatedTool("get_file", "Fetch Figma design file"),
                _FakeActivatedTool("get_nodes", "Inspect Figma nodes"),
            ]
            return SimpleNamespace(
                name=server,
                status=MCPServerStatus.CONNECTED,
                tools=tool_objs,
            ), [
                f"{server}__get_file",
                f"{server}__get_nodes",
            ]

    mgr = _FakeMCPManager()
    tool.set_context(mgr, registry)  # type: ignore[arg-type]

    requested_payloads: list[dict[str, Any]] = []

    async def requester(**kwargs: Any) -> dict[str, Any]:
        requested_payloads.append(kwargs)
        return {"authorized": True}

    tool.set_auth_requester(requester)
    result = await tool.execute(ToolInvocation(cwd=tmp_path, params={"server": "figma"}))
    assert result.success
    assert mgr.calls == 2
    assert len(requested_payloads) == 1
    assert requested_payloads[0]["server_name"] == "figma"
    assert "figma__get_file" in result.output

    # When cancelled by user, stops cleanly without looping
    class _Always401Manager:
        async def activate_server_tools(
            self, server: str, _registry: Any, tool_names: Any = None
        ):
            raise MCPAuthRequiredError(server, server_url="https://mcp.figma.com/mcp")

    cancel_tool = MCPActivateTool(cfg)
    cancel_tool.set_context(_Always401Manager(), registry)  # type: ignore[arg-type]

    async def cancel_requester(**_kwargs: Any) -> dict[str, Any]:
        return {"authorized": False, "cancelled": True, "error": "Cancelled by user"}

    cancel_tool.set_auth_requester(cancel_requester)
    cancel_result = await cancel_tool.execute(
        ToolInvocation(cwd=tmp_path, params={"server": "figma"})
    )
    assert not cancel_result.success
    assert "cancel" in (cancel_result.error or cancel_result.output).lower()


# ---------------------------------------------------------------------------
# 7. KrythService RPCs: start_mcp_auth, cancel_mcp_auth, save_mcp_token, logout_mcp
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bridge_mcp_auth_commands_and_bearer_fallback(tmp_path: Path) -> None:
    import httpx

    async def handler(method: str, target: str, headers: dict[str, str], body: bytes):
        if target in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/oauth-mcp",
        ):
            return (
                200,
                {},
                {
                    "resource": f"{server.base_url}/oauth-mcp",
                    "authorization_servers": [server.base_url],
                },
            )
        if target in (
            "/.well-known/oauth-authorization-server",
            "/.well-known/openid-configuration",
        ):
            return (
                200,
                {},
                {
                    "issuer": server.base_url,
                    "authorization_endpoint": f"{server.base_url}/authorize",
                    "token_endpoint": f"{server.base_url}/token",
                    "registration_endpoint": f"{server.base_url}/register",
                },
            )
        if target == "/register" and method == "POST":
            return 201, {}, {"client_id": "bridge-cid"}
        if target == "/token" and method == "POST":
            return (
                200,
                {},
                {
                    "access_token": "bridge-access-tok",
                    "refresh_token": "bridge-refresh-tok",
                    "expires_in": 3600,
                },
            )
        return 404, {}, {}

    async with _LoopbackHTTPServer(handler) as server:
        async def bare_handler(method: str, target: str, headers: dict[str, str], body: bytes):
            return 404, {}, {}

        async with _LoopbackHTTPServer(bare_handler) as bare_server:
            store = MCPTokenStore(path=tmp_path / "mcp_tokens.json")
            auth_manager = MCPOAuthManager(token_store=store)
            cfg = Config(
                cwd=tmp_path,
                mcp_servers={
                    "figma": MCPServerConfig(
                        transport="streamable_http",
                        url=f"{server.base_url}/oauth-mcp",
                        enabled=True,
                    ),
                    "private_api": MCPServerConfig(
                        transport="streamable_http",
                        url=f"{bare_server.base_url}/mcp",
                        enabled=True,
                    ),
                },
            )
            emitted: list[BridgeEvent] = []

            async def fake_emit(event: BridgeEvent) -> None:
                emitted.append(event)

            svc = KrythService(cfg, emit=fake_emit)
            mgr = MCPManager(cfg, cache_dir=tmp_path / "cache", auth_manager=auth_manager)
            mgr._clients["figma"] = MCPClient(
                name="figma",
                config=cfg.mcp_servers["figma"],
                cwd=tmp_path,
                auth_manager=auth_manager,
            )
            mgr._clients["private_api"] = MCPClient(
                name="private_api",
                config=cfg.mcp_servers["private_api"],
                cwd=tmp_path,
                auth_manager=auth_manager,
            )

            async def _fake_connect(name: str):
                client = mgr._clients[name]
                client.status = MCPServerStatus.CONNECTED
                client.auth_required = False
                client.authenticated = True
                return []

            mgr.connect_server = _fake_connect  # type: ignore[method-assign]
            svc._agent = SimpleNamespace(
                session=SimpleNamespace(
                    session_id="sess-test",
                    mcp_manager=mgr,
                    tool_registry=create_default_registry(cfg),
                    pending_mcp_auths={},
                    resolve_mcp_auth=lambda *_a, **_kw: False,
                ),
                mcp_manager=mgr,
            )  # type: ignore[assignment]

            # 1) Start OAuth flow for figma via handle_command
            await svc.handle_command(
                CommandRequest(type="start_mcp_auth", id="auth-1", payload={"name": "figma"})
            )
            cmd_res = next(
                (
                    e
                    for e in emitted
                    if e.data.get("command") == "start_mcp_auth"
                    and e.request_id == "auth-1"
                ),
                None,
            )
            assert cmd_res is not None, f"emitted={[(e.type, e.data) for e in emitted]}"
            assert cmd_res.data["ok"] is True, f"cmd_res={cmd_res.data}"
            auth_req = next(
                (e.data for e in emitted if e.type == "mcp_auth_required"),
                None,
            )
            assert auth_req is not None, f"emitted={[(e.type, e.data) for e in emitted]}"
            assert auth_req["server_name"] == "figma"
            assert auth_req["status"] == "waiting_for_browser"
            assert auth_req["auth_type"] == "oauth"
            auth_url = auth_req["auth_url"]
            qs = parse_qs(urlparse(auth_url).query)
            redirect_uri = qs["redirect_uri"][0]
            state = qs["state"][0]

            async with httpx.AsyncClient() as http:
                cb_resp = await http.get(
                    redirect_uri, params={"code": "ok-code", "state": state}
                )
                assert cb_resp.status_code == 200

            for _ in range(40):
                if any(e.type == "mcp_auth_complete" for e in emitted):
                    break
                await asyncio.sleep(0.05)

            complete_events = [e.data for e in emitted if e.type == "mcp_auth_complete"]
            assert len(complete_events) == 1, f"emitted={[(e.type, e.data) for e in emitted]}"
            assert complete_events[0]["server_name"] == "figma"
            assert "bridge-access-tok" not in json.dumps([e.data for e in emitted])

            # 2) Bearer fallback for private_api (no OAuth well-known endpoints)
            emitted.clear()
            await svc.handle_command(
                CommandRequest(
                    type="start_mcp_auth", id="auth-2", payload={"name": "private_api"}
                )
            )
            bearer_req = next(
                (e.data for e in emitted if e.type == "mcp_auth_required"),
                None,
            )
            assert bearer_req is not None, f"emitted={[(e.type, e.data) for e in emitted]}"
            assert bearer_req["auth_type"] == "bearer"

            # 3) save_mcp_token + logout_mcp without echoing secret
            emitted.clear()
            await svc.handle_command(
                CommandRequest(
                    type="save_mcp_token",
                    id="auth-3",
                    payload={"name": "private_api", "token": "secret-bearer-token"},
                )
            )
            assert await auth_manager.get_auth_header("private_api") == (
                "Authorization",
                "Bearer secret-bearer-token",
            )
            assert "secret-bearer-token" not in json.dumps([e.data for e in emitted])

            await svc.handle_command(
                CommandRequest(
                    type="logout_mcp", id="auth-4", payload={"name": "private_api"}
                )
            )
            assert await auth_manager.get_auth_header("private_api") is None
