"""Transport servers (stdio NDJSON and authenticated localhost HTTP/WS) for KrythService."""

from __future__ import annotations

import asyncio
import base64
import ctypes
import hashlib
import hmac
import json
import logging
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import time
from typing import Any
from urllib.parse import urlparse
import uuid

from config.config import Config, ExecutionMode
from config.loader import get_data_dir, load_config

from kryth.bridge.protocol import (
    DESKTOP_SERVICE_PROTOCOL_VERSION,
    PROTOCOL_VERSION,
    BridgeEvent,
    CommandRequest,
    make_event,
    parse_command,
    utc_now_iso,
)
logger = logging.getLogger(__name__)

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WS_HTTP_HEADER_BYTES = 32 * 1024
MAX_WS_MESSAGE_BYTES = 16 * 1024 * 1024
MAX_HTTP_BODY_BYTES = 4 * 1024 * 1024
DISCOVERY_FILENAME = "bridge.discovery.json"
LOCK_FILENAME = "bridge.lock"


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def is_allowed_local_origin(origin: str | None) -> bool:
    """Allow native clients (no Origin) or loopback/desktop origins only."""
    if origin is None or not origin.strip():
        return True
    parsed = urlparse(origin.strip())
    scheme = (parsed.scheme or "").lower()
    if scheme in {"app", "file", "tauri"}:
        return True
    if scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def extract_service_token(headers: dict[str, str], query: str) -> str | None:
    """Extract token from x-kryth-service-token, x-vulcan-service-token, Bearer, or ?token=."""
    header_token = headers.get("x-kryth-service-token") or headers.get("x-vulcan-service-token")
    if header_token and header_token.strip():
        return header_token.strip()

    auth = headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        if token:
            return token

    # Session tokens are never accepted from the URL: they arrive either in a
    # header (native clients) or as the first WebSocket message (renderer).
    return None


def default_desktop_data_root() -> Path:
    """Return the per-user directory holding desktop discovery and lock files."""
    return get_data_dir() / "desktop"


def default_webui_dist() -> Path | None:
    """Locate prebuilt Vulcan/KRYTH desktop WebUI bundle if present in the repo."""
    candidate = Path(__file__).resolve().parents[2] / "desktop" / "apps" / "vulcan-code-web" / "dist"
    if (candidate / "index.html").is_file():
        return candidate
    return None


def _read_package_version() -> str:
    try:
        from importlib.metadata import version

        return version("kryth")
    except Exception:
        return "0.1.0"


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return int(exit_code.value) == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


_HARDENED_DIRS: set[Path] = set()


def _harden_private_permissions(path: Path, *, is_dir: bool = False) -> None:
    """Restrict file or directory access to the current OS user only."""
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass
    if os.name == "nt" and is_dir:
        resolved = path.resolve()
        if resolved in _HARDENED_DIRS:
            return
        marker = resolved / ".acl_hardened"
        if marker.exists():
            _HARDENED_DIRS.add(resolved)
            return
        _HARDENED_DIRS.add(resolved)
        username = os.environ.get("USERNAME") or ""
        icacls = shutil.which("icacls")
        if username and icacls:
            try:
                res = subprocess.run(
                    [icacls, str(resolved), "/inheritance:r", "/grant:r", f"{username}:(OI)(CI)F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0:
                    try:
                        marker.write_text("1", encoding="utf-8")
                    except OSError:
                        pass
            except Exception:
                pass


def _write_private_json(path: Path, payload: dict[str, object]) -> None:
    """Atomically write JSON with user-only file permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _harden_private_permissions(path.parent, is_dir=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    _harden_private_permissions(tmp, is_dir=False)
    tmp.replace(path)
    _harden_private_permissions(path, is_dir=False)


def describe_bridge_service(
    *,
    cwd: Path | None = None,
    data_root: Path | None = None,
    vite_url: str | None = None,
) -> dict[str, object]:
    """Return Vulcan-compatible --describe launch metadata without starting Agent."""
    root = (data_root or default_desktop_data_root()).expanduser().resolve()
    resolved_vite = (vite_url or os.environ.get("KRYTH_DESKTOP_VITE_URL") or "").strip() or None
    args = ["-u", "-m", "kryth.bridge"]
    if cwd is not None:
        args.extend(["--cwd", str(cwd.resolve())])
    args.extend(["--data-root", str(root)])
    return {
        "protocolVersion": DESKTOP_SERVICE_PROTOCOL_VERSION,
        "bridgeProtocolVersion": PROTOCOL_VERSION,
        "serviceName": "kryth-bridge",
        "serviceVersion": _read_package_version(),
        "profile": "python",
        "executablePath": sys.executable,
        "executableArgs": args,
        "dataRoot": str(root),
        "discoveryPath": str(root / DISCOVERY_FILENAME),
        "lockPath": str(root / LOCK_FILENAME),
        "defaultWebUiMode": "vite" if resolved_vite else "service",
        "viteUrl": resolved_vite,
        "modes": ["ws"],
    }


class _WebSocketClient:
    """RFC 6455 WebSocket endpoint with fragmentation and size limits."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self._lock = asyncio.Lock()
        self.closed = False
        self.authenticated = False

    async def send_text(self, text: str) -> None:
        if self.closed:
            return
        payload = text.encode("utf-8")
        header = bytearray([0x81])  # FIN + text frame
        length = len(payload)
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        async with self._lock:
            if self.closed:
                return
            try:
                self.writer.write(bytes(header) + payload)
                await self.writer.drain()
            except (ConnectionError, OSError):
                self.closed = True

    async def read_text(self) -> str | None:
        fragments: list[bytes] = []
        total_bytes = 0
        collecting = False

        while not self.closed:
            try:
                head = await self.reader.readexactly(2)
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                self.closed = True
                return None

            fin = bool(head[0] & 0x80)
            opcode = head[0] & 0x0F
            masked = bool(head[1] & 0x80)
            length = head[1] & 0x7F

            if length == 126:
                length = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", await self.reader.readexactly(8))[0]

            if total_bytes + length > MAX_WS_MESSAGE_BYTES:
                await self.close_with_code(1009, "Message too big")
                return None

            mask_key = await self.reader.readexactly(4) if masked else b""
            data = await self.reader.readexactly(length) if length else b""
            if masked:
                data = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))

            if opcode == 0x8:  # close
                self.closed = True
                return None
            if opcode == 0x9:  # ping -> pong
                if len(data) <= 125:
                    async with self._lock:
                        if not self.closed:
                            self.writer.write(bytes([0x8A, len(data)]) + data)
                            await self.writer.drain()
                continue
            if opcode == 0xA:  # pong
                continue

            if opcode in {0x1, 0x2}:
                fragments = [data]
                total_bytes = len(data)
                collecting = True
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")
            elif opcode == 0x0 and collecting:
                fragments.append(data)
                total_bytes += len(data)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")

        return None

    async def close_with_code(self, code: int = 1000, reason: str = "") -> None:
        if self.closed:
            return
        self.closed = True
        payload = struct.pack("!H", code) + reason.encode("utf-8")[:123]
        frame = bytes([0x88, len(payload)]) + payload
        try:
            async with self._lock:
                self.writer.write(frame)
                await self.writer.drain()
        except (ConnectionError, OSError):
            pass
        try:
            self.writer.close()
        except Exception:
            pass


class WebSocketBridgeServer:
    """Authenticated localhost HTTP + RFC 6455 WebSocket server sharing one KrythService."""

    def __init__(
        self,
        config: Config,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        resume: str | None = None,
        service_token: str | None = None,
        data_root: Path | None = None,
        webui_dist: Path | None = None,
        eager_init: bool = False,
        service_epoch: str | None = None,
    ) -> None:
        self.config = config
        self.host = host
        self.port = port
        self.resume = resume
        self.service_token = service_token or secrets.token_urlsafe(32)
        self.data_root: Path | None = (
            data_root.expanduser().resolve() if data_root is not None else None
        )
        self.webui_dist: Path | None = (
            webui_dist.expanduser().resolve() if webui_dist is not None else None
        )
        self.eager_init = eager_init
        self.service_epoch = service_epoch or uuid.uuid4().hex
        self.started_at = utc_now_iso()

        self._server: asyncio.Server | None = None
        self.actual_port: int = port

        self._clients: set[_WebSocketClient] = set()
        self._service: KrythService | None = None
        self._service_lock = asyncio.Lock()
        self._init_task: asyncio.Task[None] | None = None
        self._init_failed: str | None = None
        self._request_waiters: dict[str, asyncio.Future[BridgeEvent]] = {}
        self._discovery_path: Path | None = (
            self.data_root / DISCOVERY_FILENAME if self.data_root is not None else None
        )
        self._lock_path: Path | None = (
            self.data_root / LOCK_FILENAME if self.data_root is not None else None
        )

    async def _broadcast_event(self, event: BridgeEvent) -> None:
        if event.request_id and event.type in {"command_result", "state_snapshot"}:
            waiter = self._request_waiters.pop(event.request_id, None)
            if waiter is not None and not waiter.done():
                waiter.set_result(event)

        payload = event.to_json()
        stale: list[_WebSocketClient] = []
        for client in list(self._clients):
            if not getattr(client, "authenticated", False):
                continue
            await client.send_text(payload)
            if client.closed:
                stale.append(client)
        for client in stale:
            self._clients.discard(client)

    def _service_status_label(self) -> str:
        if self._init_failed:
            return "failed"
        if self._service is not None:
            return "ready"
        return "starting"

    def _write_discovery(self, status: str) -> None:
        if self._discovery_path is None:
            return
        port = self.actual_port or self.port
        _write_private_json(
            self._discovery_path,
            {
                "host": self.host,
                "port": port,
                "baseUrl": f"http://{self.host}:{port}",
                "pid": os.getpid(),
                "startedAt": self.started_at,
                "serviceEpoch": self.service_epoch,
                "serviceToken": self.service_token,
                "status": status,
                "protocol": PROTOCOL_VERSION,
            },
        )

    def _acquire_lock_and_recover_stale(self) -> None:
        if self._lock_path is None:
            return
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        _harden_private_permissions(self._lock_path.parent, is_dir=True)
        for attempt in range(50):
            if self._lock_path.exists():
                stale = True
                try:
                    lock_data = json.loads(self._lock_path.read_text(encoding="utf-8"))
                    existing_pid = int(lock_data.get("pid") or 0)
                    if existing_pid and existing_pid != os.getpid() and _is_pid_alive(existing_pid):
                        stale = False
                except Exception:
                    stale = True
                if not stale:
                    if attempt < 49:
                        time.sleep(0.1)
                        continue
                    raise RuntimeError(
                        f"Another KRYTH desktop service is already active (lock: {self._lock_path})."
                    )
                self._cleanup_state_files()
            try:
                _write_private_json(
                    self._lock_path,
                    {
                        "pid": os.getpid(),
                        "startedAt": self.started_at,
                        "serviceEpoch": self.service_epoch,
                    },
                )
                return
            except Exception:
                if attempt < 49:
                    time.sleep(0.1)
                    continue
                raise

    def _cleanup_state_files(self) -> None:
        for path in (self._discovery_path, self._lock_path):
            if path is not None and path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass

    async def _ensure_service(self) -> tuple[KrythService, bool]:
        async with self._service_lock:
            if self._service is not None:
                return self._service, False
            started = time.perf_counter()
            # Import the service (and the heavy Agent dependency graph) lazily
            # so the listener binds and /health answers before Python loads
            # the agent, tools, and provider modules.
            from kryth.bridge.service import KrythService

            service = KrythService(
                self.config,
                emit=self._broadcast_event,
                resume=self.resume,
                service_epoch=self.service_epoch,
                started_at=self.started_at,
            )
            await service.start()
            self._service = service
            self._init_failed = None
            self._write_discovery("ready")
            logger.info(
                "startup.timing service_ready_ms=%.1f port=%s",
                (time.perf_counter() - started) * 1000,
                self.actual_port,
            )
            return service, True

    async def _initialize_in_background(self) -> None:
        try:
            await self._ensure_service()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._init_failed = f"{type(exc).__name__}: {exc}"
            self._write_discovery("failed")

    def _cors_headers(self, origin: str | None) -> str:
        if origin and is_allowed_local_origin(origin):
            return (
                f"Access-Control-Allow-Origin: {origin}\r\n"
                "Vary: Origin\r\n"
                "Access-Control-Allow-Headers: content-type, x-kryth-service-token, x-vulcan-service-token, authorization\r\n"
                "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
            )
        return ""

    @staticmethod
    async def _send_http_response(
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: bytes,
        *,
        content_type: str = "application/json",
        extra_headers: str = "",
    ) -> None:
        resp = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"{extra_headers}"
            "Connection: close\r\n\r\n"
        ).encode("ascii") + body
        writer.write(resp)
        await writer.drain()
        writer.close()

    @staticmethod
    async def _send_http_error(
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: str,
        *,
        extra_headers: str = "",
    ) -> None:
        await WebSocketBridgeServer._send_http_response(
            writer,
            status,
            reason,
            body.encode("utf-8"),
            content_type="application/json",
            extra_headers=extra_headers,
        )

    async def _serve_static_webui(
        self, writer: asyncio.StreamWriter, req_path: str, extra_headers: str
    ) -> bool:
        if self.webui_dist is None or not self.webui_dist.is_dir():
            return False
        clean_rel = req_path.lstrip("/")
        if not clean_rel:
            clean_rel = "index.html"
        root = self.webui_dist.resolve()
        candidate = (root / clean_rel).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            await self._send_http_error(
                writer,
                403,
                "Forbidden",
                '{"error":"path escapes webui root"}',
                extra_headers=extra_headers,
            )
            return True
        if not candidate.is_file():
            if "." not in Path(clean_rel).name:
                candidate = root / "index.html"
            else:
                await self._send_http_error(
                    writer,
                    404,
                    "Not Found",
                    '{"error":"asset not found"}',
                    extra_headers=extra_headers,
                )
                return True
        if not candidate.is_file():
            return False
        mime, _ = mimetypes.guess_type(str(candidate))
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/json",
        }:
            content_type = f"{content_type}; charset=utf-8"
        await self._send_http_response(
            writer,
            200,
            "OK",
            candidate.read_bytes(),
            content_type=content_type,
            extra_headers=f"{extra_headers}Cache-Control: no-store\r\n",
        )
        return True

    async def _handle_http_rpc(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
        extra_headers: str,
    ) -> None:
        raw_len = headers.get("content-length")
        if raw_len is None:
            await self._send_http_error(
                writer,
                411,
                "Length Required",
                '{"error":"Content-Length required"}',
                extra_headers=extra_headers,
            )
            return
        try:
            content_length = int(raw_len)
        except ValueError:
            await self._send_http_error(
                writer,
                400,
                "Bad Request",
                '{"error":"invalid Content-Length"}',
                extra_headers=extra_headers,
            )
            return
        if content_length < 0 or content_length > MAX_HTTP_BODY_BYTES:
            await self._send_http_error(
                writer,
                413,
                "Payload Too Large",
                '{"error":"RPC payload too large"}',
                extra_headers=extra_headers,
            )
            return

        try:
            body_bytes = await reader.readexactly(content_length)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            await self._send_http_error(
                writer,
                400,
                "Bad Request",
                '{"error":"incomplete RPC body"}',
                extra_headers=extra_headers,
            )
            return

        try:
            req = json.loads(body_bytes.decode("utf-8"))
        except Exception as exc:
            await self._send_http_error(
                writer,
                400,
                "Bad Request",
                json.dumps({"error": f"Invalid JSON: {exc}"}),
                extra_headers=extra_headers,
            )
            return

        if not isinstance(req, dict):
            await self._send_http_error(
                writer,
                400,
                "Bad Request",
                '{"error":"RPC request must be a JSON object"}',
                extra_headers=extra_headers,
            )
            return

        method = str(req.get("method") or req.get("type") or "").strip()
        if not method:
            await self._send_http_error(
                writer,
                400,
                "Bad Request",
                '{"error":"RPC method is required"}',
                extra_headers=extra_headers,
            )
            return

        raw_params = req.get("params") if "params" in req else req.get("payload")
        if raw_params is None:
            params: dict[str, Any] = {}
        elif isinstance(raw_params, dict):
            params = raw_params
        else:
            await self._send_http_error(
                writer,
                400,
                "Bad Request",
                '{"error":"RPC params must be an object"}',
                extra_headers=extra_headers,
            )
            return

        rpc_id = str(req.get("id") or uuid.uuid4().hex[:12])

        if method == "startup.snapshot":
            if self._service is not None:
                snap = self._service.startup_snapshot()
            else:
                snap = {
                    "ready": False,
                    "phase": "failed" if self._init_failed else "bootstrapping",
                    "serviceEpoch": self.service_epoch,
                    "startedAt": self.started_at,
                    "steps": [
                        {
                            "id": "kryth-agent",
                            "label": self._init_failed or "Initializing KRYTH Python engine",
                            "status": "failed" if self._init_failed else "running",
                        }
                    ],
                }
            await self._send_http_response(
                writer,
                200,
                "OK",
                json.dumps({"id": rpc_id, "ok": True, "result": snap}, ensure_ascii=False).encode(
                    "utf-8"
                ),
                extra_headers=extra_headers,
            )
            return

        service, _ = await self._ensure_service()
        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[BridgeEvent] = loop.create_future()
        self._request_waiters[rpc_id] = waiter
        mapped_cmd = "shutdown" if method in {"shutdown", "service.shutdown"} else method
        try:
            keep_going = await service.handle_command(
                CommandRequest(type=mapped_cmd, payload=params, id=rpc_id)
            )
            ev = await asyncio.wait_for(waiter, timeout=30.0)
        except asyncio.TimeoutError:
            self._request_waiters.pop(rpc_id, None)
            await self._send_http_response(
                writer,
                504,
                "Gateway Timeout",
                json.dumps(
                    {
                        "id": rpc_id,
                        "ok": False,
                        "error": {"code": "timeout", "message": f"RPC '{method}' timed out."},
                    }
                ).encode("utf-8"),
                extra_headers=extra_headers,
            )
            return
        except Exception as exc:
            self._request_waiters.pop(rpc_id, None)
            await self._send_http_response(
                writer,
                500,
                "Internal Server Error",
                json.dumps(
                    {
                        "id": rpc_id,
                        "ok": False,
                        "error": {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"},
                    }
                ).encode("utf-8"),
                extra_headers=extra_headers,
            )
            return

        if ev.type == "state_snapshot":
            envelope: dict[str, Any] = {"id": rpc_id, "ok": True, "result": ev.data}
        else:
            ok = bool(ev.data.get("ok", True))
            if ok:
                envelope = {"id": rpc_id, "ok": True, "result": ev.data.get("data", ev.data)}
            else:
                envelope = {
                    "id": rpc_id,
                    "ok": False,
                    "error": {
                        "code": "command_failed",
                        "message": str(ev.data.get("message") or f"Command '{method}' failed."),
                    },
                }

        await self._send_http_response(
            writer,
            200,
            "OK",
            json.dumps(envelope, ensure_ascii=False, default=str).encode("utf-8"),
            extra_headers=extra_headers,
        )
        if not keep_going:
            asyncio.create_task(self.stop())

    async def _handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw_headers = await reader.readuntil(b"\r\n\r\n")
        except Exception:
            writer.close()
            return

        if len(raw_headers) > MAX_WS_HTTP_HEADER_BYTES:
            await self._send_http_error(
                writer, 431, "Request Header Fields Too Large", '{"error":"headers too large"}'
            )
            return

        header_lines = raw_headers.decode("utf-8", errors="replace").split("\r\n")
        request_line = header_lines[0] if header_lines else ""
        parts = request_line.split(" ", 2)
        method = parts[0].upper() if len(parts) >= 1 else ""
        raw_target = parts[1] if len(parts) >= 2 else "/"
        parsed_target = urlparse(raw_target)

        headers: dict[str, str] = {}
        for line in header_lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        # 1. Local origin enforcement (blocks cross-site WebSocket hijacking / CSRF).
        origin = headers.get("origin")
        if not is_allowed_local_origin(origin):
            await self._send_http_error(
                writer, 403, "Forbidden", '{"error":"origin not allowed"}'
            )
            return

        cors = self._cors_headers(origin)
        if method == "OPTIONS":
            await self._send_http_response(writer, 204, "No Content", b"", extra_headers=cors)
            return

        # Serve static desktop WebUI bundle when requested by Electron/browser window.
        if (
            method == "GET"
            and "sec-websocket-key" not in headers
            and parsed_target.path not in {"/health", "/rpc", "/ws"}
            and await self._serve_static_webui(writer, parsed_target.path, cors)
        ):
            return

        # 2. Per-instance token authentication (header or first WS message).
        supplied = extract_service_token(headers, parsed_target.query)
        master_ok = supplied is not None and hmac.compare_digest(supplied, self.service_token)

        pre_authenticated = master_ok
        ws_key = headers.get("sec-websocket-key")
        is_websocket = bool(ws_key)

        # A supplied-but-wrong token is always rejected immediately. A missing
        # token on a WebSocket handshake is allowed so the client can
        # authenticate with the session token as its first message (never in
        # the URL). HTTP endpoints require a valid token up front.
        if supplied is not None and not pre_authenticated:
            await self._send_http_error(
                writer,
                401,
                "Unauthorized",
                '{"error":"invalid or missing service token"}',
                extra_headers=cors,
            )
            return

        if not pre_authenticated and not is_websocket:
            await self._send_http_error(
                writer,
                401,
                "Unauthorized",
                '{"error":"invalid or missing service token"}',
                extra_headers=cors,
            )
            return

        # 3. Authenticated health check endpoint for desktop launcher verification.
        if method == "GET" and parsed_target.path == "/health" and "sec-websocket-key" not in headers:
            port = self.actual_port or self.port
            body = json.dumps(
                {
                    "status": self._service_status_label(),
                    "host": self.host,
                    "port": port,
                    "baseUrl": f"http://{self.host}:{port}",
                    "pid": os.getpid(),
                    "startedAt": self.started_at,
                    "protocol": PROTOCOL_VERSION,
                    "serviceEpoch": self.service_epoch,
                    "activeClients": len(self._clients),
                }
            ).encode("utf-8")
            await self._send_http_response(
                writer,
                200,
                "OK",
                body,
                extra_headers=f"{cors}Cache-Control: no-store\r\n",
            )
            return

        # 4. Authenticated HTTP POST /rpc endpoint.
        if method == "POST" and parsed_target.path == "/rpc":
            await self._handle_http_rpc(reader, writer, headers, cors)
            return

        if not is_websocket:
            await self._send_http_error(
                writer, 400, "Bad Request", '{"error":"missing Sec-WebSocket-Key"}', extra_headers=cors
            )
            return

        accept = base64.b64encode(
            hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        )
        writer.write(response.encode("ascii"))
        await writer.drain()

        ws = _WebSocketClient(reader, writer)
        ws.authenticated = pre_authenticated
        service = None
        try:
            if not ws.authenticated:
                try:
                    first = await asyncio.wait_for(ws.read_text(), timeout=10.0)
                except asyncio.TimeoutError:
                    await ws.close_with_code(4401, "Authentication timed out")
                    return
                if first is None:
                    return
                try:
                    auth_msg = json.loads(first)
                    token = str(
                        (auth_msg.get("payload") or {}).get("token")
                        or auth_msg.get("token")
                        or ""
                    )
                except Exception:
                    token = ""
                if not token or not hmac.compare_digest(token, self.service_token):
                    await ws.close_with_code(4401, "Invalid session token")
                    return
                ws.authenticated = True

            self._clients.add(ws)
            service, just_started = await self._ensure_service()
            if not just_started:
                # Reconnecting or secondary client receives an authoritative state snapshot.
                snap = make_event("session_ready", service._build_state_snapshot(), seq=service._seq)
                await ws.send_text(snap.to_json())

            conn_tasks: set[asyncio.Task[Any]] = set()
            while True:
                msg = await ws.read_text()
                if msg is None:
                    break
                try:
                    cmd = parse_command(msg)
                except Exception as exc:
                    err_ev = make_event(
                        "notice",
                        {"level": "error", "message": f"Invalid command: {exc}"},
                        seq=service._seq,
                    )
                    await ws.send_text(err_ev.to_json())
                    continue

                if cmd.type in {"submit_prompt", "send_message"}:
                    # Run long agent turns as background tasks so the WebSocket
                    # reader continues processing `cancel`, `approval_response`,
                    # `browser_action_response`, and `get_state` immediately.
                    task = asyncio.create_task(service.handle_command(cmd))
                    conn_tasks.add(task)
                    task.add_done_callback(conn_tasks.discard)
                else:
                    keep_going = await service.handle_command(cmd)
                    if not keep_going:
                        asyncio.create_task(self.stop())
                        break
        finally:
            self._clients.discard(ws)
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except Exception:
                pass
            # A dropped desktop connection must not leave an agent turn hanging
            # on an interactive future that nobody can answer anymore, unless
            # another authenticated bridge client is still active.
            has_active_clients = any(
                getattr(client, "authenticated", False) for client in self._clients
            )
            if (
                service is not None
                and not getattr(service, "_shutting_down", False)
                and not has_active_clients
            ):
                try:
                    await service._cancel_pending_user_inputs("Bridge client disconnected.")
                    await service._cancel_pending_mcp_auths("Bridge client disconnected.")
                except Exception:
                    pass

    async def start(self) -> int:
        self._acquire_lock_and_recover_stale()
        self._server = await asyncio.start_server(
            self._handle_connection, self.host, self.port
        )
        sockets = self._server.sockets or []
        if sockets:
            self.actual_port = sockets[0].getsockname()[1]
        self._write_discovery("starting")
        if self.eager_init:
            self._init_task = asyncio.create_task(self._initialize_in_background())
        return self.actual_port

    async def serve_forever(self) -> None:
        if self._server is None:
            await self.start()
        assert self._server is not None
        loop = asyncio.get_running_loop()
        for sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
            if sig is not None:
                try:
                    loop.add_signal_handler(sig, lambda: asyncio.create_task(self.stop()))
                except (NotImplementedError, RuntimeError):
                    pass
        try:
            async with self._server:
                await self._server.serve_forever()
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def stop(self) -> None:
        if getattr(self, "_stopping", False):
            return
        self._stopping = True
        if self._init_task is not None and not self._init_task.done():
            self._init_task.cancel()
            try:
                await self._init_task
            except (asyncio.CancelledError, Exception):
                pass
            self._init_task = None
        for waiter in list(self._request_waiters.values()):
            if not waiter.done():
                waiter.cancel()
        self._request_waiters.clear()
        for client in list(self._clients):
            await client.close_with_code(1001, "Server shutting down")
        self._clients.clear()
        if self._service is not None:
            await self._service.close()
            self._service = None
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self._cleanup_state_files()


def run_bridge_cli(
    *,
    cwd: Path | None = None,
    resume: str | None = None,
    ws: bool = False,
    host: str = "127.0.0.1",
    port: int = 0,
    service_token: str | None = None,
    upgrade_notice: str | None = None,
    describe: bool = False,
    data_root: Path | None = None,
    webui_dist: Path | None = None,
    gui_launch: bool = False,
) -> None:
    if describe:
        desc = json.dumps(
            describe_bridge_service(cwd=cwd, data_root=data_root),
            ensure_ascii=False,
        ) + "\n"
        if sys.stdout is not None:
            sys.stdout.write(desc)
            sys.stdout.flush()
        else:
            logger.info("describe %s", desc.strip())
        return

    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    t0 = time.perf_counter()
    config = load_config(cwd=cwd)
    logger.info("startup.timing config_loaded_ms=%.1f cwd=%s", (time.perf_counter() - t0) * 1000, config.cwd)
    resolved_data_root = data_root or default_desktop_data_root()
    resolved_webui = webui_dist or default_webui_dist()
    # `0` asks the OS for a free loopback port; the desktop launcher reads the
    # assigned port from the structured ready line below.
    resolved_port = port
    resolved_token = service_token or os.environ.get("KRYTH_BRIDGE_TOKEN") or None
    server = WebSocketBridgeServer(
        config,
        host=host,
        port=resolved_port,
        resume=resume,
        service_token=resolved_token,
        data_root=resolved_data_root,
        webui_dist=resolved_webui,
        eager_init=True,
    )

    async def _run_ws() -> None:
        bound = await server.start()
        logger.info(
            "startup.timing bridge_bound_ms=%.1f port=%s total_ms=%.1f",
            (time.perf_counter() - t0) * 1000,
            bound,
            (time.perf_counter() - t0) * 1000,
        )
        ready_line = json.dumps(
            {
                "port": bound,
                "type": "bridge_listening",
                "host": host,
                "protocol": PROTOCOL_VERSION,
                "service_epoch": server.service_epoch,
                "discovery_path": str(resolved_data_root / DISCOVERY_FILENAME),
            }
        ) + "\n"
        if sys.stdout is not None:
            sys.stdout.write(ready_line)
            sys.stdout.flush()
        else:
            # In windowed/PyInstaller builds stdout may be None; log instead
            logger.info("bridge_listening %s", ready_line.strip())
        await server.serve_forever()

    try:
        asyncio.run(_run_ws())
    except KeyboardInterrupt:
        pass
