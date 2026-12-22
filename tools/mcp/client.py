"""Official MCP Python SDK client adapter for KRYTH (stdio, Streamable HTTP, SSE)."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
import ctypes
from dataclasses import dataclass, field
from datetime import timedelta
from enum import Enum
import inspect
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any, Awaitable, Callable

import httpx
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client

from config.config import MCPServerConfig
from config.keyring_store import resolve_mcp_value
from tools.mcp.auth import KRYTHOAuthHttpAuth, MCPOAuthManager

logger = logging.getLogger(__name__)


class MCPServerStatus(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


@dataclass
class MCPToolInfo:
    name: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)
    server_name: str = ""
    read_only_hint: bool | None = None
    destructive_hint: bool | None = None
    idempotent_hint: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "server_name": self.server_name,
            "read_only_hint": self.read_only_hint,
            "destructive_hint": self.destructive_hint,
            "idempotent_hint": self.idempotent_hint,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MCPToolInfo":
        return cls(
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""),
            input_schema=dict(data.get("input_schema") or {}),
            server_name=str(data.get("server_name") or ""),
            read_only_hint=data.get("read_only_hint"),
            destructive_hint=data.get("destructive_hint"),
            idempotent_hint=data.get("idempotent_hint"),
        )


def _win32_short_path(path_str: str) -> str:
    """Return 8.3 short path on Windows when available so cmd.exe /s /c avoids quote stripping."""
    if sys.platform != "win32" or " " not in path_str:
        return path_str
    try:
        buf = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetShortPathNameW(path_str, buf, len(buf))
        if 0 < length < len(buf) and buf.value:
            return buf.value
    except Exception:
        pass
    return path_str


def _resolve_stdio_command(command: str) -> str:
    """Resolve stdio executable cleanly via PATH (supporting Windows .exe/.cmd/.bat)."""
    cmd = command.strip()
    resolved = shutil.which(cmd)
    if resolved:
        return resolved
    if sys.platform == "win32":
        for ext in (".exe", ".cmd", ".bat"):
            candidate = shutil.which(f"{cmd}{ext}")
            if candidate:
                return candidate
    return cmd


def _prepare_stdio_command_and_args(command: str, args: list[str]) -> tuple[str, list[str]]:
    """Normalize stdio command & args so Windows never emits interactive cmd.exe banners."""
    cmd = command.strip()
    if not cmd:
        raise ValueError("MCP stdio command cannot be empty.")

    resolved = _resolve_stdio_command(cmd)
    if sys.platform != "win32":
        return resolved, list(args)

    resolved_name = Path(resolved).name.lower()
    if resolved_name in {"cmd", "cmd.exe"}:
        remaining = list(args)
        while remaining and remaining[0].lower() in {"/d", "/s", "/q"}:
            remaining.pop(0)
        if remaining and remaining[0].lower() == "/k":
            raise ValueError(
                "Refusing to spawn interactive 'cmd.exe /k' for stdio MCP server; "
                "use the executable directly or non-interactive '/c'."
            )
        if remaining and remaining[0].lower() == "/c":
            remaining.pop(0)
        if not remaining:
            raise ValueError(
                "Refusing to spawn interactive 'cmd.exe' without a command for stdio MCP server."
            )
        # If the wrapped target resolves to an actual executable or .cmd shim, normalize recursively.
        first_resolved = shutil.which(remaining[0])
        if first_resolved:
            return _prepare_stdio_command_and_args(first_resolved, remaining[1:])
        comspec = shutil.which("cmd.exe") or os.environ.get("ComSpec") or "cmd.exe"
        return comspec, ["/d", "/s", "/c", *remaining]

    suffix = Path(resolved).suffix.lower()
    if suffix in {".cmd", ".bat"}:
        comspec = shutil.which("cmd.exe") or os.environ.get("ComSpec") or "cmd.exe"
        shim = _win32_short_path(resolved)
        if " " in shim:
            # When 8.3 short paths are unavailable on a volume, prefixing `call` stops `cmd /s /c`
            # from stripping outer quotes around `"path with spaces.cmd"`.
            return comspec, ["/d", "/s", "/c", "call", resolved, *args]
        return comspec, ["/d", "/s", "/c", shim, *args]

    return resolved, list(args)


def _install_headless_stdio_patcher() -> bool:
    """Force ``CREATE_NO_WINDOW`` on every MCP stdio server KRYTH spawns.

    The MCP SDK applies ``CREATE_NO_WINDOW`` on its first Windows attempt but
    silently retries *without* creation flags if that attempt raises, which
    hands the server a fresh console -- and on Windows 11 that console opens a
    Windows Terminal window, once per MCP server start. The same window the
    Bash tool had to fight. The Windows fallback path (``subprocess.Popen``)
    has the identical hole.

    KRYTH owns the spawn, so KRYTH owns the flag: replace the SDK's Windows
    process factory with one that never drops ``CREATE_NO_WINDOW``. The SDK's
    Job Object handling (which kills the whole server process tree when the
    bridge dies) is preserved.

    Returns True when the patch was installed.
    """
    import mcp.client.stdio as stdio_mod

    if getattr(stdio_mod, "_kryth_headless_patched", False):
        return True

    original = getattr(stdio_mod, "create_windows_process", None)
    if original is None:
        logger.debug(
            "MCP SDK exposes no create_windows_process; MCP spawn flags stay as-is."
        )
        return False

    async def _kryth_create_windows_process(  # type: ignore[no-untyped-def]
        command: str,
        args: list[str],
        env: dict[str, str] | None = None,
        errlog: Any = None,
        cwd: Any = None,
    ) -> Any:
        # Never fall back to `original`, which retries without CREATE_NO_WINDOW
        # and allocates a visible console/Windows Terminal window.
        return await _spawn_windows_headless(
            command,
            args,
            env,
            errlog,
            cwd,
            original=None,
        )

    stdio_mod.create_windows_process = _kryth_create_windows_process
    stdio_mod._kryth_headless_patched = True
    logger.debug("Installed headless (CREATE_NO_WINDOW) MCP stdio spawn patch.")
    return True


async def _spawn_windows_headless(
    command: str,
    args: list[str],
    env: dict[str, str] | None,
    errlog: Any,
    cwd: Any,
    *,
    original: Any = None,
) -> Any:
    """Spawn an MCP stdio server on Windows without ever showing a console.

    Mirrors the MCP SDK's Windows behaviour (Job Object so the server tree
    dies with the bridge) but pins ``CREATE_NO_WINDOW`` on *every* attempt --
    the SDK retries without it, which is what pops the console window.

    stdin/stdout stay piped because the JSON-RPC channel of a stdio MCP
    server runs over them.
    """
    import anyio
    import subprocess

    try:
        from mcp.os.win32.utilities import (
            FallbackProcess,
            _create_job_object,
            _maybe_assign_process_to_job,
        )
    except Exception:  # pragma: no cover - depends on the SDK version
        FallbackProcess = None  # type: ignore[assignment,misc]
        _create_job_object = None  # type: ignore[assignment]
        _maybe_assign_process_to_job = None  # type: ignore[assignment]

    job = None
    if _create_job_object is not None:
        try:
            job = _create_job_object()
        except Exception:
            job = None

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    stderr_target = errlog if errlog is not None else subprocess.DEVNULL
    open_kwargs: dict[str, Any] = {
        "env": env,
        "stdin": asyncio.subprocess.PIPE,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": stderr_target,
        "cwd": cwd,
        "creationflags": creationflags,
    }

    try:
        process = await anyio.open_process([command, *args], **open_kwargs)
    except NotImplementedError:
        # Windows event loops without async subprocess support: keep CREATE_NO_WINDOW
        # pinned directly on Popen instead of calling SDK fallback (which drops it).
        if FallbackProcess is None:
            raise
        popen_obj = subprocess.Popen(
            [command, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr_target,
            env=env,
            cwd=cwd,
            bufsize=0,
            creationflags=creationflags,
        )
        process = FallbackProcess(popen_obj)
    except Exception:
        # Retry WITH the creation flags. The SDK retries without them here,
        # which is exactly what allocates a console window.
        process = await anyio.open_process([command, *args], **open_kwargs)

    if job is not None and _maybe_assign_process_to_job is not None:
        try:
            _maybe_assign_process_to_job(process, job)
        except Exception:
            logger.debug("Could not assign MCP server to job object.", exc_info=True)

    return process


def _stdio_child_env(server_name: str, cfg_env: dict[str, str] | None) -> dict[str, str]:
    """Build sanitized child process env with silent npm/npx output while preserving user overrides."""
    resolved_env_overrides = {
        str(k): resolve_mcp_value(server_name, str(v), cfg_env)
        for k, v in (cfg_env or {}).items()
    }
    env = os.environ.copy()
    # Prevent npx / npm chatter and ANSI codes from corrupting stdout JSON-RPC framing.
    env.setdefault("npm_config_loglevel", "silent")
    env.setdefault("npm_config_update_notifier", "false")
    env.setdefault("npm_config_fund", "false")
    env.setdefault("npm_config_audit", "false")
    env.setdefault("npm_config_yes", "true")
    env.setdefault("NO_COLOR", "1")
    env.update(resolved_env_overrides)
    return env


class MCPClient:
    """Single-server MCP client backed by the official `mcp.ClientSession` SDK."""

    def __init__(
        self,
        name: str,
        config: MCPServerConfig,
        cwd: Path,
        *,
        user_input_requester: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        auth_manager: MCPOAuthManager | None = None,
    ) -> None:
        self.name = name
        self.config = config
        self.cwd = cwd
        self._user_input_requester = user_input_requester
        self._auth_manager = auth_manager or MCPOAuthManager()
        self.status = MCPServerStatus.DISCONNECTED
        self._session: ClientSession | None = None
        # Retained only for test doubles that inject a mock `_client` directly.
        self._client: Any | None = None
        self._exit_stack: AsyncExitStack | None = None
        self._connect_lock = asyncio.Lock()

        self._tools: dict[str, MCPToolInfo] = {}
        self._in_flight_actions: set[str] = set()
        self.last_used_at: float = time.monotonic()
        self.last_error: str | None = None
        self.auth_required: bool = False
        self.auth_type: str | None = None
        self.last_www_authenticate: str | None = None
        self.authenticated: bool = self._has_stored_or_header_auth()

    def _has_stored_or_header_auth(self) -> bool:
        if self._auth_manager.token_store.has_credentials(self.name):
            return True
        headers = getattr(self.config, "headers", None) or {}
        return any(str(k).lower() == "authorization" and str(v).strip() for k, v in headers.items())

    @staticmethod
    def _is_http_401(exc: BaseException) -> tuple[bool, str | None]:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        if status_code == 401:
            hdrs = getattr(getattr(exc, "response", None), "headers", None)
            www_auth = hdrs.get("www-authenticate") if hdrs else None
            return True, str(www_auth) if www_auth else None
        text = str(exc).lower()
        if "401" in text and ("unauthorized" in text or "client error '401" in text):
            return True, None
        return False, None

    @property
    def tools(self) -> list[MCPToolInfo]:
        return list(self._tools.values())

    def set_user_input_requester(
        self,
        requester: Callable[..., Awaitable[dict[str, Any]]] | None,
    ) -> None:
        """Attach or update the async user-input suspension callback for MCP elicitation."""
        self._user_input_requester = requester

    @staticmethod
    def _coerce_elicit_scalar(raw_val: Any, prop_def: dict[str, Any]) -> Any:
        ptype = str(prop_def.get("type") or "string").lower()
        if ptype == "boolean":
            if isinstance(raw_val, bool):
                return raw_val
            return str(raw_val).strip().lower() in {"1", "true", "yes", "y", "on"}
        if ptype == "integer":
            try:
                return int(str(raw_val).strip())
            except (TypeError, ValueError):
                return 0
        if ptype == "number":
            try:
                return float(str(raw_val).strip())
            except (TypeError, ValueError):
                return 0.0
        if ptype == "array":
            if isinstance(raw_val, list):
                return [str(v) for v in raw_val]
            return [s.strip() for s in str(raw_val).split(",") if s.strip()]
        return "" if raw_val is None else str(raw_val)

    async def _handle_elicitation(self, context: Any, params: Any) -> Any:
        """Route MCP `elicitation/create` requests through Session's user-input mechanism."""
        del context
        from mcp import types as mcp_types

        if self._user_input_requester is None:
            return mcp_types.ErrorData(
                code=mcp_types.INVALID_REQUEST,
                message="Interactive user input is unavailable for MCP elicitation.",
            )

        mode = getattr(params, "mode", None) or ("url" if hasattr(params, "url") else "form")
        message = str(getattr(params, "message", "") or f"MCP server '{self.name}' requests input.")

        try:
            if mode == "url":
                url = str(getattr(params, "url", "") or "")
                prompt = f"{message}\n\nOpen URL: {url}" if url else message
                resp = await self._user_input_requester(
                    question=prompt,
                    options=["Completed", "Decline"],
                    multi_select=False,
                    input_type="confirm",
                    allow_custom=False,
                    source=f"mcp:{self.name}",
                    extra={
                        "url": url,
                        "elicitation_id": getattr(params, "elicitationId", None),
                    },
                )
                if resp.get("skipped"):
                    return mcp_types.ElicitResult(action="decline")
                ans = str(resp.get("answer") or "").strip().lower()
                if ans in {"decline", "no", "cancel", "false"}:
                    return mcp_types.ElicitResult(action="decline")
                return mcp_types.ElicitResult(action="accept")

            schema = getattr(params, "requestedSchema", None) or {}
            props = (
                schema.get("properties")
                if isinstance(schema, dict) and isinstance(schema.get("properties"), dict)
                else {}
            )

            if len(props) == 1:
                field_name, raw_def = next(iter(props.items()))
                prop_def = raw_def if isinstance(raw_def, dict) else {}
                ptype = str(prop_def.get("type") or "string").lower()
                enum_vals = prop_def.get("enum")
                if not enum_vals and ptype == "array" and isinstance(prop_def.get("items"), dict):
                    enum_vals = prop_def["items"].get("enum")
                options = [str(v) for v in enum_vals] if isinstance(enum_vals, list) else []
                lower_key = f"{field_name} {prop_def.get('format', '')}".lower()
                if "password" in lower_key or "secret" in lower_key or "token" in lower_key or "api_key" in lower_key:
                    input_type = "secret"
                elif ptype == "boolean":
                    input_type = "confirm"
                    if not options:
                        options = ["Yes", "No"]
                else:
                    input_type = "text"

                desc = str(prop_def.get("description") or prop_def.get("title") or field_name)
                question = message if desc.lower() in message.lower() else f"{message}\n\nField: {desc}"
                resp = await self._user_input_requester(
                    question=question,
                    options=options,
                    multi_select=(ptype == "array"),
                    input_type=input_type,
                    allow_custom=not bool(options and ptype == "boolean"),
                    source=f"mcp:{self.name}",
                )
                if resp.get("skipped"):
                    return mcp_types.ElicitResult(action="decline")
                coerced = self._coerce_elicit_scalar(resp.get("answer"), prop_def)
                return mcp_types.ElicitResult(action="accept", content={field_name: coerced})

            if props:
                field_lines = [
                    f"- {fname} ({(fdef or {}).get('type', 'string')}): {(fdef or {}).get('description') or (fdef or {}).get('title') or ''}".strip()
                    for fname, fdef in props.items()
                ]
                question = f"{message}\n\nProvide values as JSON or key=value lines for:\n" + "\n".join(field_lines)
                has_secret = any(
                    any(k in str(fname).lower() for k in ("secret", "password", "token", "api_key"))
                    for fname in props
                )
                resp = await self._user_input_requester(
                    question=question,
                    options=[],
                    multi_select=False,
                    input_type="secret" if has_secret else "text",
                    allow_custom=True,
                    source=f"mcp:{self.name}",
                )
                if resp.get("skipped"):
                    return mcp_types.ElicitResult(action="decline")
                raw_ans = resp.get("answer")
                if isinstance(raw_ans, dict):
                    parsed_content = {
                        fname: self._coerce_elicit_scalar(raw_ans.get(fname), fdef if isinstance(fdef, dict) else {})
                        for fname, fdef in props.items()
                        if fname in raw_ans
                    }
                    return mcp_types.ElicitResult(action="accept", content=parsed_content)
                ans_text = str(raw_ans or "").strip()
                parsed_dict: dict[str, Any] = {}
                try:
                    loaded = json.loads(ans_text)
                    if isinstance(loaded, dict):
                        parsed_dict = loaded
                except Exception:
                    for line in ans_text.splitlines():
                        if "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            if k in props:
                                parsed_dict[k] = self._coerce_elicit_scalar(
                                    v.strip(),
                                    props[k] if isinstance(props[k], dict) else {},
                                )
                if not parsed_dict and ans_text:
                    first_name = next(iter(props))
                    first_def = props[first_name] if isinstance(props[first_name], dict) else {}
                    parsed_dict[first_name] = self._coerce_elicit_scalar(ans_text, first_def)
                return mcp_types.ElicitResult(action="accept", content=parsed_dict)

            resp = await self._user_input_requester(
                question=message,
                options=[],
                multi_select=False,
                input_type="text",
                allow_custom=True,
                source=f"mcp:{self.name}",
            )
            if resp.get("skipped"):
                return mcp_types.ElicitResult(action="decline")
            return mcp_types.ElicitResult(action="accept", content={"value": str(resp.get("answer") or "")})
        except asyncio.CancelledError:
            return mcp_types.ElicitResult(action="cancel")

    async def _list_all_tools(self, session: ClientSession) -> dict[str, MCPToolInfo]:
        discovered: dict[str, MCPToolInfo] = {}
        cursor: str | None = None
        while True:
            result = await session.list_tools(cursor=cursor)
            for tool in result.tools:
                ann = getattr(tool, "annotations", None)
                discovered[tool.name] = MCPToolInfo(
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=dict(tool.inputSchema) if hasattr(tool, "inputSchema") and tool.inputSchema else {},
                    server_name=self.name,
                    read_only_hint=getattr(ann, "readOnlyHint", None) if ann is not None else None,
                    destructive_hint=getattr(ann, "destructiveHint", None) if ann is not None else None,
                    idempotent_hint=getattr(ann, "idempotentHint", None) if ann is not None else None,
                )
            cursor = getattr(result, "nextCursor", None)
            if not cursor:
                break
        return discovered

    async def _open_stdio(self, stack: AsyncExitStack) -> tuple[Any, Any]:
        assert self.config.command
        # Make sure the server never gets a console window on Windows.
        _install_headless_stdio_patcher()
        env = _stdio_child_env(self.name, self.config.env)
        resolved_args = [
            resolve_mcp_value(self.name, str(arg), self.config.env)
            for arg in self.config.args
        ]
        command, final_args = _prepare_stdio_command_and_args(
            self.config.command,
            resolved_args,
        )
        params = StdioServerParameters(
            command=command,
            args=final_args,
            env=env,
            cwd=str(self.config.cwd or self.cwd),
        )
        # In `--windowed` Windows executables `sys.stderr` can be None/invalid;
        # provide a dedicated devnull handle so anyio does not fail calling fileno().
        errlog_file = stack.enter_context(open(os.devnull, "w", encoding="utf-8"))
        return await stack.enter_async_context(stdio_client(params, errlog=errlog_file))

    async def _open_http(self, stack: AsyncExitStack) -> tuple[Any, Any]:
        assert self.config.url
        headers = {
            str(k): resolve_mcp_value(self.name, str(v), self.config.env)
            for k, v in (self.config.headers or {}).items()
        }
        stored_hdr = await self._auth_manager.get_auth_header(self.name)
        if stored_hdr is not None:
            h_name, h_val = stored_hdr
            headers[h_name] = h_val
        http_auth = KRYTHOAuthHttpAuth(self.name, self._auth_manager)
        transport_mode = (self.config.transport or "auto").lower()

        if transport_mode in {"auto", "streamable_http"}:
            try:
                http_client = await stack.enter_async_context(
                    httpx.AsyncClient(
                        headers=headers,
                        auth=http_auth,
                        timeout=httpx.Timeout(self.config.startup_timeout, read=300.0),
                    )
                )
                read_stream, write_stream, _ = await stack.enter_async_context(
                    streamable_http_client(self.config.url, http_client=http_client)
                )
                return read_stream, write_stream
            except Exception as exc:
                if transport_mode == "streamable_http":
                    raise exc
                logger.debug(
                    "Streamable HTTP unavailable for MCP '%s' (%s); falling back to SSE",
                    self.name,
                    exc,
                )

        sse_kwargs: dict[str, Any] = {
            "headers": headers or None,
            "timeout": min(float(self.config.startup_timeout), 30.0),
        }
        try:
            sse_sig = inspect.signature(sse_client)
            if "auth" in sse_sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sse_sig.parameters.values()
            ):
                sse_kwargs["auth"] = http_auth
        except (TypeError, ValueError):
            pass

        return await stack.enter_async_context(
            sse_client(
                self.config.url,
                **sse_kwargs,
            )
        )

    async def connect(self) -> None:
        async with self._connect_lock:
            if self.status == MCPServerStatus.CONNECTED and (self._session is not None or self._client is not None):
                self.last_used_at = time.monotonic()
                return

            await self._close_stack()
            self.status = MCPServerStatus.CONNECTING
            self.last_error = None
            self.auth_required = False
            self.last_www_authenticate = None
            stack = AsyncExitStack()
            try:
                if self.config.command:
                    read_stream, write_stream = await self._open_stdio(stack)
                elif self.config.url:
                    read_stream, write_stream = await self._open_http(stack)
                else:
                    raise ValueError(f"MCP server '{self.name}' has neither command nor url")

                session_kwargs: dict[str, Any] = {}
                if self._user_input_requester is not None:
                    try:
                        sig = inspect.signature(ClientSession)
                        has_param = "elicitation_callback" in sig.parameters or any(
                            p.kind == inspect.Parameter.VAR_KEYWORD
                            for p in sig.parameters.values()
                        )
                    except (TypeError, ValueError):
                        has_param = False
                    if has_param:
                        session_kwargs["elicitation_callback"] = self._handle_elicitation

                session = await stack.enter_async_context(
                    ClientSession(
                        read_stream,
                        write_stream,
                        **session_kwargs,
                    )
                )
                await session.initialize()
                discovered = await self._list_all_tools(session)

                self._exit_stack = stack
                self._session = session
                self._tools = discovered
                self.status = MCPServerStatus.CONNECTED
                self.last_used_at = time.monotonic()
                self.last_error = None
                self.auth_required = False
                self.authenticated = self._has_stored_or_header_auth()
            except BaseException as exc:
                # The MCP SDK reports transport failures (a 401 from a remote
                # server, for example) by failing one task in the transport's
                # anyio task group. That cancels its siblings, so the failure
                # arrives here as a CancelledError -- a BaseException that
                # `except Exception` would miss, silently killing the whole
                # agent turn. Unwrap the task group's exception to recover the
                # real cause (e.g. "401 Unauthorized") and report that instead.
                cause = exc
                if isinstance(exc, asyncio.CancelledError):
                    recovered = await self._recover_transport_error(stack)
                    if recovered is not None:
                        cause = recovered
                if isinstance(cause, Exception):
                    logger.warning("Failed to connect to MCP server '%s': %s", self.name, cause)
                    is_401, www_auth = self._is_http_401(cause)
                    self.status = MCPServerStatus.ERROR
                    err_str = str(cause) or cause.__class__.__name__
                    if is_401:
                        self.auth_required = True
                        self.authenticated = False
                        self.last_www_authenticate = www_auth
                        self.auth_type = self.auth_type or ("oauth" if self.config.url else "bearer")
                        if "401" not in err_str or "unauthorized" not in err_str.lower():
                            err_str = f"401 Unauthorized: {err_str}"
                    self.last_error = err_str
                    self._tools.clear()
                    self._session = None
                    try:
                        await stack.aclose()
                    except Exception:
                        pass
                    self._exit_stack = None
                else:
                    # A genuine cancellation (shutdown, timeout) must keep
                    # propagating so the caller can act on it.
                    self.status = MCPServerStatus.DISCONNECTED
                    self._tools.clear()
                    self._session = None
                    self._exit_stack = None
                    raise


    @staticmethod
    def _first_real_exception(exc: BaseException) -> BaseException | None:
        """Pull the first non-cancellation exception out of an exception group.

        The MCP SDK's anyio task groups surface a transport failure (an HTTP
        401, say) as an ``ExceptionGroup`` whose leaves include both the real
        error and the ``CancelledError`` used to unwind the siblings.
        """
        leaves = getattr(exc, "exceptions", None)
        if not leaves:
            return None
        for leaf in leaves:
            if isinstance(leaf, asyncio.CancelledError):
                continue
            nested = MCPClient._first_real_exception(leaf)
            if nested is not None:
                return nested
            if isinstance(leaf, Exception):
                return leaf
        return None

    async def _recover_transport_error(self, stack: AsyncExitStack) -> Exception | None:
        """Recover the real cause behind an MCP transport cancellation.

        Closing the exit stack is what surfaces the SDK's task-group
        exception (the HTTP status error, the DNS failure, ...). The stack is
        left closed, which is exactly the state the failure path wants.
        """
        try:
            await stack.aclose()
        except BaseException as close_exc:  # noqa: BLE001 - groups are normal here
            recovered = self._first_real_exception(close_exc)
            if recovered is not None:
                return recovered
            if isinstance(close_exc, Exception):
                return close_exc
        return None

    async def _close_stack(self) -> None:
        self._session = None
        stack = self._exit_stack
        self._exit_stack = None
        if stack is not None:
            try:
                await stack.aclose()
            except Exception as exc:
                logger.debug("Ignoring MCP close error for '%s': %s", self.name, exc)

    async def disconnect(self) -> None:
        await self._close_stack()
        self._client = None
        self._tools.clear()
        self.last_error = None
        self.status = MCPServerStatus.DISCONNECTED

    async def reconnect(self) -> None:
        """Disconnect (best-effort) and re-establish the MCP client connection."""
        try:
            await self.disconnect()
        except Exception:
            self._session = None
            self._client = None
            self._exit_stack = None
            self.status = MCPServerStatus.DISCONNECTED
        await asyncio.wait_for(self.connect(), timeout=self.config.startup_timeout)

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        # Test-double path when tests inject a custom `_client` mock directly.
        if self._session is None and self._client is not None:
            if self.status != MCPServerStatus.CONNECTED:
                raise RuntimeError(f"Not connected to the server: {self.name}")
            try:
                coro = self._client.call_tool(
                    tool_name,
                    arguments,
                    timeout=timeout,
                    raise_on_error=False,
                )
                result = await (asyncio.wait_for(coro, timeout=timeout + 2.0) if timeout is not None else coro)
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                raise
            except Exception as exc:
                if exc.__class__.__name__ != "ToolError":
                    self.status = MCPServerStatus.ERROR
                raise
            return self._format_call_result(result)

        if not self._session or self.status != MCPServerStatus.CONNECTED:
            raise RuntimeError(f"Not connected to the server: {self.name}")

        self.last_used_at = time.monotonic()
        read_td = timedelta(seconds=float(timeout)) if timeout is not None else None
        try:
            coro = self._session.call_tool(
                tool_name,
                arguments or {},
                read_timeout_seconds=read_td,
            )
            if timeout is not None:
                result = await asyncio.wait_for(coro, timeout=float(timeout) + 2.0)
            else:
                result = await coro
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            raise
        except Exception as exc:
            if exc.__class__.__name__ != "ToolError":
                self.status = MCPServerStatus.ERROR
            raise

        self.last_used_at = time.monotonic()
        return self._format_call_result(result)

    @staticmethod
    def _format_call_result(result: Any) -> dict[str, Any]:
        output: list[str] = []
        for item in getattr(result, "content", None) or []:
            if hasattr(item, "text") and item.text is not None:
                output.append(str(item.text))
            elif hasattr(item, "model_dump"):
                output.append(json.dumps(item.model_dump(), ensure_ascii=False))
            else:
                output.append(str(item))

        structured = getattr(result, "structuredContent", None)
        if not output and structured is not None:
            output.append(json.dumps(structured, indent=2, ensure_ascii=False))

        is_error = (
            getattr(result, "isError", None) is True
            or getattr(result, "is_error", None) is True
        )
        return {
            "output": "\n".join(output),
            "is_error": is_error,
            "structured": structured,
        }
