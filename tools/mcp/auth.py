"""MCP OAuth 2.1 (PKCE + Dynamic Client Registration) & credential persistence.

Supports remote HTTP / SSE MCP servers returning ``HTTP 401 Unauthorized``:
1. Parses ``WWW-Authenticate`` and discovers RFC 9728 Protected Resource Metadata
   and RFC 8414 / OpenID Authorization Server Metadata.
2. Performs RFC 7591 Dynamic Client Registration (caching ``client_id`` per server).
3. Generates S256 PKCE parameters and runs a temporary local HTTP ``/callback``
   server on ``127.0.0.1:0`` while surfacing ``auth_url`` to the UI/browser.
4. Persists OAuth tokens and manual Bearer tokens atomically in ``<data_dir>/mcp_tokens.json``
   and refreshes expired ``access_token``s automatically using ``refresh_token``.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import html
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from typing import Any, Awaitable, Callable
import urllib.parse

import httpx

from config.loader import get_data_dir

logger = logging.getLogger(__name__)

_DEFAULT_CALLBACK_TIMEOUT_SEC = 300.0
_TOKEN_REFRESH_LEEWAY_SEC = 60.0
_WWW_AUTH_PARAM_RE = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^\s,]+))')

_CALLBACK_SUCCESS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>KRYTH Authorization Complete</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background: #111; color: #f5f5f5; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
  .card { border: 1px solid #333; background: #1a1a1a; padding: 28px 32px; border-radius: 8px; max-width: 420px; text-align: center; }
  h1 { font-size: 18px; margin: 0 0 8px; }
  p { font-size: 14px; color: #bbb; margin: 0; line-height: 1.5; }
</style>
</head>
<body>
  <div class="card">
    <h1>Authorized!</h1>
    <p>You can close this tab and return to KRYTH.</p>
  </div>
</body>
</html>
"""


def _callback_error_html(message: str) -> str:
    safe_msg = html.escape(message or "Authorization failed.")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>KRYTH Authorization Error</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #111; color: #f5f5f5; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
  .card {{ border: 1px solid #522; background: #1a1a1a; padding: 28px 32px; border-radius: 8px; max-width: 420px; text-align: center; }}
  h1 {{ font-size: 18px; margin: 0 0 8px; color: #ff8a8a; }}
  p {{ font-size: 14px; color: #bbb; margin: 0; line-height: 1.5; }}
</style>
</head>
<body>
  <div class="card">
    <h1>Authorization failed</h1>
    <p>{safe_msg}</p>
  </div>
</body>
</html>
"""


class MCPAuthRequiredError(RuntimeError):
    """Raised when an HTTP/SSE MCP server rejects a connection with HTTP 401."""

    def __init__(
        self,
        server_name: str,
        server_url: str,
        *,
        auth_type: str = "oauth",
        www_authenticate: str | None = None,
        metadata: "MCPOAuthMetadata | None" = None,
        message: str | None = None,
    ) -> None:
        self.server_name = server_name
        self.server_url = server_url
        self.auth_type = auth_type
        self.www_authenticate = www_authenticate
        self.metadata = metadata
        default_msg = (
            f"Sign in required for MCP server '{server_name}' ({server_url})."
        )
        super().__init__(message or default_msg)


@dataclass
class MCPOAuthMetadata:
    """Discovered OAuth 2.1 endpoints and capabilities for an MCP server."""

    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None = None
    scopes_supported: list[str] = field(default_factory=list)
    code_challenge_methods_supported: list[str] = field(default_factory=lambda: ["S256"])
    issuer: str | None = None
    resource: str | None = None


def parse_www_authenticate(header: str | None) -> dict[str, str]:
    """Extract challenge parameters such as ``resource_metadata`` and ``scope``."""
    if not header:
        return {}
    params: dict[str, str] = {}
    for key, quoted_val, bare_val in _WWW_AUTH_PARAM_RE.findall(header):
        params[key.lower()] = quoted_val if quoted_val != "" else bare_val
    return params


def generate_pkce_pair() -> tuple[str, str]:
    """Return ``(code_verifier, code_challenge_s256)`` for OAuth 2.1 PKCE."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _origin_of(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def _build_prm_urls(server_url: str, www_authenticate: str | None = None) -> list[str]:
    """Build RFC 9728 protected-resource metadata URLs in priority order."""
    candidates: list[str] = []
    www_params = parse_www_authenticate(www_authenticate)
    if www_params.get("resource_metadata"):
        candidates.append(www_params["resource_metadata"])

    parsed = urllib.parse.urlparse(server_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    if path and path != "/":
        candidates.append(f"{origin}/.well-known/oauth-protected-resource{path}")
    candidates.append(f"{origin}/.well-known/oauth-protected-resource")

    deduped: list[str] = []
    for item in candidates:
        if item and item not in deduped:
            deduped.append(item)
    return deduped


def _build_as_metadata_urls(issuer_or_origin: str) -> list[str]:
    """Build RFC 8414 / OIDC authorization server discovery URLs."""
    parsed = urllib.parse.urlparse(issuer_or_origin)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.strip("/")
    candidates: list[str] = []
    if path:
        candidates.append(f"{origin}/.well-known/oauth-authorization-server/{path}")
        candidates.append(f"{origin}/.well-known/openid-configuration/{path}")
    candidates.append(f"{origin}/.well-known/oauth-authorization-server")
    candidates.append(f"{origin}/.well-known/openid-configuration")

    deduped: list[str] = []
    for item in candidates:
        if item not in deduped:
            deduped.append(item)
    return deduped


def _validate_discovery_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return True
    # Allow loopback HTTP strictly for automated local test harnesses.
    if parsed.scheme == "http" and (parsed.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}:
        return True
    return False


async def discover_oauth_metadata(
    server_url: str,
    *,
    www_authenticate: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 8.0,
) -> MCPOAuthMetadata | None:
    """Discover OAuth 2.1 endpoints for ``server_url``; returns None if Bearer/manual only."""
    if not server_url or not _validate_discovery_url(server_url):
        return None

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=timeout, follow_redirects=True)
    try:
        prm_data: dict[str, Any] | None = None
        www_params = parse_www_authenticate(www_authenticate)
        for prm_url in _build_prm_urls(server_url, www_authenticate):
            if not _validate_discovery_url(prm_url):
                continue
            try:
                resp = await client.get(prm_url, headers={"Accept": "application/json"})
                if resp.status_code == 200:
                    loaded = resp.json()
                    if isinstance(loaded, dict):
                        prm_data = loaded
                        break
            except Exception:
                continue

        as_bases: list[str] = []
        if prm_data and isinstance(prm_data.get("authorization_servers"), list):
            for entry in prm_data["authorization_servers"]:
                if isinstance(entry, str) and entry.strip():
                    as_bases.append(entry.strip())
        origin = _origin_of(server_url)
        if origin not in as_bases:
            as_bases.append(origin)

        as_meta: dict[str, Any] | None = None
        for as_base in as_bases:
            for meta_url in _build_as_metadata_urls(as_base):
                if not _validate_discovery_url(meta_url):
                    continue
                try:
                    resp = await client.get(meta_url, headers={"Accept": "application/json"})
                    if resp.status_code == 200:
                        loaded = resp.json()
                        if (
                            isinstance(loaded, dict)
                            and isinstance(loaded.get("authorization_endpoint"), str)
                            and isinstance(loaded.get("token_endpoint"), str)
                        ):
                            as_meta = loaded
                            break
                except Exception:
                    continue
            if as_meta is not None:
                break

        if as_meta is None:
            return None

        scopes: list[str] = []
        if www_params.get("scope"):
            scopes.extend(s for s in www_params["scope"].split() if s)
        elif prm_data and isinstance(prm_data.get("scopes_supported"), list):
            scopes.extend(str(s) for s in prm_data["scopes_supported"] if s)
        elif isinstance(as_meta.get("scopes_supported"), list):
            scopes.extend(str(s) for s in as_meta["scopes_supported"] if s)

        methods_raw = as_meta.get("code_challenge_methods_supported")
        methods = [str(m) for m in methods_raw] if isinstance(methods_raw, list) and methods_raw else ["S256"]

        return MCPOAuthMetadata(
            authorization_endpoint=str(as_meta["authorization_endpoint"]),
            token_endpoint=str(as_meta["token_endpoint"]),
            registration_endpoint=(
                str(as_meta["registration_endpoint"])
                if isinstance(as_meta.get("registration_endpoint"), str)
                else None
            ),
            scopes_supported=scopes,
            code_challenge_methods_supported=methods,
            issuer=str(as_meta["issuer"]) if isinstance(as_meta.get("issuer"), str) else None,
            resource=(
                str(prm_data["resource"])
                if prm_data and isinstance(prm_data.get("resource"), str)
                else server_url
            ),
        )
    finally:
        if owns_client:
            await client.aclose()


class MCPTokenStore:
    """Atomic, private-permission token storage in ``<data_dir>/mcp_tokens.json``."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path or (get_data_dir() / "mcp_tokens.json")

    def _read_all(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    str(k): dict(v)
                    for k, v in raw.items()
                    if isinstance(k, str) and isinstance(v, dict)
                }
        except Exception as exc:
            logger.debug("Could not read MCP token store '%s': %s", self.path, exc)
        return {}

    def _write_all(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def get(self, server_name: str) -> dict[str, Any] | None:
        return self._read_all().get(server_name)

    def set(self, server_name: str, record: dict[str, Any]) -> None:
        data = self._read_all()
        data[server_name] = dict(record)
        self._write_all(data)

    def update(self, server_name: str, fields: dict[str, Any]) -> dict[str, Any]:
        data = self._read_all()
        merged = dict(data.get(server_name) or {})
        merged.update(fields)
        data[server_name] = merged
        self._write_all(data)
        return merged

    def clear(self, server_name: str) -> bool:
        data = self._read_all()
        if server_name not in data:
            return False
        del data[server_name]
        self._write_all(data)
        return True

    def has_credentials(self, server_name: str) -> bool:
        rec = self.get(server_name)
        if not rec:
            return False
        return bool(rec.get("access_token") or rec.get("bearer_token"))

    def public_status(self, server_name: str) -> dict[str, Any]:
        """Return non-secret auth status flags safe to send to frontend UI."""
        rec = self.get(server_name)
        if not rec:
            return {
                "authenticated": False,
                "auth_type": None,
                "has_refresh_token": False,
                "expires_at": None,
            }
        has_token = bool(rec.get("access_token") or rec.get("bearer_token"))
        return {
            "authenticated": has_token,
            "auth_type": rec.get("auth_type") or ("bearer" if rec.get("bearer_token") else "oauth"),
            "has_refresh_token": bool(rec.get("refresh_token")),
            "expires_at": rec.get("expires_at"),
        }


class _LocalOAuthCallbackServer:
    """Ephemeral ``127.0.0.1:0`` HTTP server capturing a single OAuth ``/callback``."""

    def __init__(self, expected_state: str) -> None:
        self.expected_state = expected_state
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0
        self.redirect_uri: str = ""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._result_future: asyncio.Future[str] | None = None

    async def start(self) -> str:
        self._loop = asyncio.get_running_loop()
        self._result_future = self._loop.create_future()
        self._server = await asyncio.start_server(
            self._handle_client,
            host="127.0.0.1",
            port=0,
        )
        sockets = self._server.sockets or []
        if not sockets:
            raise RuntimeError("Failed to bind local OAuth callback port.")
        self.port = int(sockets[0].getsockname()[1])
        self.redirect_uri = f"http://127.0.0.1:{self.port}/callback"
        return self.redirect_uri

    async def wait_for_code(self, timeout: float = _DEFAULT_CALLBACK_TIMEOUT_SEC) -> str:
        if self._result_future is None:
            raise RuntimeError("Callback server has not been started.")
        return await asyncio.wait_for(self._result_future, timeout=timeout)

    async def close(self) -> None:
        if self._result_future is not None and not self._result_future.done():
            self._result_future.cancel()
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=2.0)
            except Exception:
                pass
            self._server = None

    async def _send_html(
        self,
        writer: asyncio.StreamWriter,
        status_line: str,
        body_html: str,
    ) -> None:
        encoded = body_html.encode("utf-8")
        response = (
            f"HTTP/1.1 {status_line}\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(encoded)}\r\n"
            "Connection: close\r\n"
            "Cache-Control: no-store\r\n"
            "\r\n"
        ).encode("ascii") + encoded
        writer.write(response)
        await writer.drain()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            request_line = raw_line.decode("latin-1", errors="replace").strip()
            # Drain remaining headers cleanly
            for _ in range(64):
                hdr = await asyncio.wait_for(reader.readline(), timeout=2.0)
                if hdr in (b"", b"\r\n", b"\n"):
                    break

            parts = request_line.split()
            target = parts[1] if len(parts) >= 2 else "/"
            parsed = urllib.parse.urlparse(target)
            if parsed.path not in {"/callback", "/callback/"}:
                await self._send_html(writer, "404 Not Found", _callback_error_html("Unknown callback path."))
                return

            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            err = (query.get("error") or [""])[0].strip()
            err_desc = (query.get("error_description") or [""])[0].strip()
            state = (query.get("state") or [""])[0]
            code = (query.get("code") or [""])[0].strip()

            if err:
                msg = f"{err}: {err_desc}".strip(": ")
                await self._send_html(writer, "400 Bad Request", _callback_error_html(msg))
                if self._result_future and not self._result_future.done():
                    self._result_future.set_exception(RuntimeError(f"OAuth authorization rejected: {msg}"))
                return

            if not state or not secrets.compare_digest(state, self.expected_state):
                await self._send_html(writer, "400 Bad Request", _callback_error_html("Invalid OAuth state parameter."))
                if self._result_future and not self._result_future.done():
                    self._result_future.set_exception(RuntimeError("OAuth state mismatch."))
                return

            if not code:
                await self._send_html(writer, "400 Bad Request", _callback_error_html("Missing authorization code."))
                if self._result_future and not self._result_future.done():
                    self._result_future.set_exception(RuntimeError("OAuth callback omitted authorization code."))
                return

            await self._send_html(writer, "200 OK", _CALLBACK_SUCCESS_HTML)
            if self._result_future and not self._result_future.done():
                self._result_future.set_result(code)
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


@dataclass
class ActiveOAuthAttempt:
    """Represents a live in-progress PKCE OAuth authorization flow."""

    server_name: str
    auth_url: str
    redirect_uri: str
    state: str
    code_verifier: str
    metadata: MCPOAuthMetadata
    client_id: str
    client_secret: str | None
    server_url: str
    _callback_server: _LocalOAuthCallbackServer
    _wait_task: asyncio.Task[dict[str, Any]] | None = None

    async def cancel(self) -> None:
        if self._wait_task is not None and not self._wait_task.done():
            self._wait_task.cancel()
        await self._callback_server.close()


class MCPOAuthManager:
    """Manages OAuth 2.1 registration, PKCE login, refresh, and Bearer token fallback."""

    def __init__(
        self,
        token_store: MCPTokenStore | None = None,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self.token_store = token_store or MCPTokenStore()
        self._http_client_factory = http_client_factory
        self._refresh_locks: dict[str, asyncio.Lock] = {}
        self._active_attempts: dict[str, ActiveOAuthAttempt] = {}

    def _new_client(self, timeout: float = 15.0) -> httpx.AsyncClient:
        if self._http_client_factory is not None:
            return self._http_client_factory()
        return httpx.AsyncClient(timeout=timeout, follow_redirects=True)

    def _lock_for(self, server_name: str) -> asyncio.Lock:
        lock = self._refresh_locks.get(server_name)
        if lock is None:
            lock = asyncio.Lock()
            self._refresh_locks[server_name] = lock
        return lock

    async def register_client(
        self,
        server_name: str,
        server_url: str,
        metadata: MCPOAuthMetadata,
        redirect_uri: str,
    ) -> tuple[str, str | None]:
        """Register or return cached RFC 7591 client credentials for ``server_name``."""
        cached = self.token_store.get(server_name) or {}
        if (
            cached.get("client_id")
            and cached.get("server_url") == server_url
            and (
                not cached.get("registration_endpoint")
                or cached.get("registration_endpoint") == metadata.registration_endpoint
            )
        ):
            return str(cached["client_id"]), (
                str(cached["client_secret"]) if cached.get("client_secret") else None
            )

        if not metadata.registration_endpoint:
            raise RuntimeError(
                f"OAuth server for '{server_name}' did not advertise a dynamic client registration endpoint."
            )

        reg_payload: dict[str, Any] = {
            "client_name": "KRYTH Desktop",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
        if metadata.scopes_supported:
            reg_payload["scope"] = " ".join(metadata.scopes_supported)

        client = self._new_client()
        try:
            resp = await client.post(
                metadata.registration_endpoint,
                json=reg_payload,
                headers={"Accept": "application/json"},
            )
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"Dynamic client registration failed ({resp.status_code}): {resp.text[:300]}"
                )
            data = resp.json()
        finally:
            await client.aclose()

        client_id = str(data.get("client_id") or "").strip()
        if not client_id:
            raise RuntimeError("Authorization server registration response omitted 'client_id'.")
        client_secret = (
            str(data["client_secret"]).strip() if data.get("client_secret") else None
        )

        self.token_store.update(
            server_name,
            {
                "server_url": server_url,
                "auth_type": "oauth",
                "client_id": client_id,
                **({"client_secret": client_secret} if client_secret else {}),
                "authorization_endpoint": metadata.authorization_endpoint,
                "token_endpoint": metadata.token_endpoint,
                "registration_endpoint": metadata.registration_endpoint,
            },
        )
        return client_id, client_secret

    async def start_oauth_flow(
        self,
        server_name: str,
        server_url: str,
        metadata: MCPOAuthMetadata,
        *,
        callback_timeout: float = _DEFAULT_CALLBACK_TIMEOUT_SEC,
    ) -> ActiveOAuthAttempt:
        """Start local callback server, register client if needed, and return ``ActiveOAuthAttempt``."""
        prior = self._active_attempts.pop(server_name, None)
        if prior is not None:
            await prior.cancel()

        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(32)
        cb_server = _LocalOAuthCallbackServer(expected_state=state)
        redirect_uri = await cb_server.start()

        try:
            client_id, client_secret = await self.register_client(
                server_name, server_url, metadata, redirect_uri
            )
        except Exception:
            await cb_server.close()
            raise

        query_params: dict[str, str] = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if metadata.scopes_supported:
            query_params["scope"] = " ".join(metadata.scopes_supported)
        if metadata.resource:
            query_params["resource"] = metadata.resource

        sep = "&" if "?" in metadata.authorization_endpoint else "?"
        auth_url = f"{metadata.authorization_endpoint}{sep}{urllib.parse.urlencode(query_params)}"

        attempt = ActiveOAuthAttempt(
            server_name=server_name,
            auth_url=auth_url,
            redirect_uri=redirect_uri,
            state=state,
            code_verifier=verifier,
            metadata=metadata,
            client_id=client_id,
            client_secret=client_secret,
            server_url=server_url,
            _callback_server=cb_server,
        )
        self._active_attempts[server_name] = attempt
        return attempt

    async def complete_oauth_attempt(
        self,
        attempt: ActiveOAuthAttempt,
        *,
        callback_timeout: float = _DEFAULT_CALLBACK_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        """Await browser callback redirect, exchange code for tokens, and persist securely."""
        try:
            code = await attempt._callback_server.wait_for_code(timeout=callback_timeout)
            token_data = await self._exchange_code(attempt, code)
            return token_data
        finally:
            await attempt._callback_server.close()
            if self._active_attempts.get(attempt.server_name) is attempt:
                self._active_attempts.pop(attempt.server_name, None)

    async def _exchange_code(
        self,
        attempt: ActiveOAuthAttempt,
        code: str,
    ) -> dict[str, Any]:
        form: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": attempt.redirect_uri,
            "client_id": attempt.client_id,
            "code_verifier": attempt.code_verifier,
        }
        if attempt.client_secret:
            form["client_secret"] = attempt.client_secret
        if attempt.metadata.resource:
            form["resource"] = attempt.metadata.resource

        client = self._new_client()
        try:
            resp = await client.post(
                attempt.metadata.token_endpoint,
                data=form,
                headers={"Accept": "application/json"},
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"OAuth token exchange failed ({resp.status_code}): {resp.text[:300]}")
            payload = resp.json()
        finally:
            await client.aclose()

        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("OAuth token response did not contain 'access_token'.")

        expires_in = payload.get("expires_in")
        expires_at = (
            time.time() + float(expires_in)
            if isinstance(expires_in, (int, float)) and expires_in > 0
            else None
        )
        record: dict[str, Any] = {
            "auth_type": "oauth",
            "server_url": attempt.server_url,
            "header_name": "Authorization",
            "access_token": access_token,
            "token_type": str(payload.get("token_type") or "Bearer"),
            "expires_at": expires_at,
            "client_id": attempt.client_id,
            "token_endpoint": attempt.metadata.token_endpoint,
            "authorization_endpoint": attempt.metadata.authorization_endpoint,
            "registration_endpoint": attempt.metadata.registration_endpoint,
        }
        if payload.get("refresh_token"):
            record["refresh_token"] = str(payload["refresh_token"])
        if payload.get("scope"):
            record["scope"] = str(payload["scope"])
        if attempt.client_secret:
            record["client_secret"] = attempt.client_secret

        self.token_store.update(attempt.server_name, record)
        return record

    async def refresh_access_token(self, server_name: str) -> str | None:
        """Refresh ``access_token`` via stored ``refresh_token``. Returns new token or None."""
        async with self._lock_for(server_name):
            rec = self.token_store.get(server_name)
            if not rec:
                return None
            refresh_token = str(rec.get("refresh_token") or "").strip()
            token_endpoint = str(rec.get("token_endpoint") or "").strip()
            client_id = str(rec.get("client_id") or "").strip()
            if not refresh_token or not token_endpoint or not client_id:
                return None

            form: dict[str, str] = {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
            }
            if rec.get("client_secret"):
                form["client_secret"] = str(rec["client_secret"])

            client = self._new_client()
            try:
                resp = await client.post(
                    token_endpoint,
                    data=form,
                    headers={"Accept": "application/json"},
                )
                if resp.status_code >= 400:
                    logger.debug(
                        "Token refresh failed for '%s' (%s)", server_name, resp.status_code
                    )
                    return None
                payload = resp.json()
            except Exception as exc:
                logger.debug("Token refresh error for '%s': %s", server_name, exc)
                return None
            finally:
                await client.aclose()

            new_access = str(payload.get("access_token") or "").strip()
            if not new_access:
                return None

            expires_in = payload.get("expires_in")
            expires_at = (
                time.time() + float(expires_in)
                if isinstance(expires_in, (int, float)) and expires_in > 0
                else None
            )
            updates: dict[str, Any] = {
                "access_token": new_access,
                "expires_at": expires_at,
                "token_type": str(payload.get("token_type") or rec.get("token_type") or "Bearer"),
            }
            if payload.get("refresh_token"):
                updates["refresh_token"] = str(payload["refresh_token"])
            if payload.get("scope"):
                updates["scope"] = str(payload["scope"])

            self.token_store.update(server_name, updates)
            return new_access

    async def get_auth_header(self, server_name: str) -> tuple[str, str] | None:
        """Return ``(header_name, header_value)`` for stored OAuth or Bearer token."""
        rec = self.token_store.get(server_name)
        if not rec:
            return None

        auth_type = str(rec.get("auth_type") or "oauth")
        header_name = str(rec.get("header_name") or "Authorization").strip() or "Authorization"

        if auth_type == "bearer" or rec.get("bearer_token"):
            raw = str(rec.get("bearer_token") or rec.get("access_token") or "").strip()
            if not raw:
                return None
            if header_name.lower() == "authorization" and " " not in raw:
                return header_name, f"Bearer {raw}"
            return header_name, raw

        access_token = str(rec.get("access_token") or "").strip()
        expires_at = rec.get("expires_at")
        needs_refresh = (
            not access_token
            or (
                isinstance(expires_at, (int, float))
                and time.time() >= (float(expires_at) - _TOKEN_REFRESH_LEEWAY_SEC)
            )
        )
        if needs_refresh and rec.get("refresh_token"):
            refreshed = await self.refresh_access_token(server_name)
            if refreshed:
                access_token = refreshed
        if not access_token:
            return None
        return header_name, f"Bearer {access_token}"

    def save_bearer_token(
        self,
        server_name: str,
        token: str,
        *,
        server_url: str = "",
        header_name: str = "Authorization",
    ) -> dict[str, Any]:
        """Persist manual Bearer/API key credentials safely in MCPTokenStore."""
        clean_token = token.strip()
        clean_header = header_name.strip() or "Authorization"
        return self.token_store.update(
            server_name,
            {
                "auth_type": "bearer",
                "server_url": server_url,
                "header_name": clean_header,
                "bearer_token": clean_token,
            },
        )

    async def cancel_attempt(self, server_name: str) -> bool:
        attempt = self._active_attempts.pop(server_name, None)
        if attempt is None:
            return False
        await attempt.cancel()
        return True

    def logout(self, server_name: str) -> bool:
        return self.token_store.clear(server_name)


class KRYTHOAuthHttpAuth(httpx.Auth):
    """``httpx.Auth`` adapter injecting stored Bearer tokens and auto-refreshing on 401."""

    def __init__(self, server_name: str, auth_manager: MCPOAuthManager) -> None:
        self.server_name = server_name
        self.auth_manager = auth_manager

    async def async_auth_flow(self, request: httpx.Request):
        hdr = await self.auth_manager.get_auth_header(self.server_name)
        if hdr is not None:
            name, value = hdr
            request.headers.setdefault(name, value)

        response = yield request
        if response.status_code == 401:
            refreshed = await self.auth_manager.refresh_access_token(self.server_name)
            if refreshed:
                rec = self.auth_manager.token_store.get(self.server_name) or {}
                hname = str(rec.get("header_name") or "Authorization")
                request.headers[hname] = f"Bearer {refreshed}"
                yield request
