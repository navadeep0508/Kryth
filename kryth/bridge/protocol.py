"""Structured JSON event and command protocol for KRYTH frontends.

Both the OpenTUI terminal client and the Vulcan Code desktop client consume
this exact contract over stdio NDJSON or localhost WebSocket.
"""

from __future__ import annotations

from dataclasses import dataclass, field
try:
    from pydantic import BaseModel, Field
except Exception:  # pragma: no cover - pydantic is a core dependency
    BaseModel = None  # type: ignore[misc, assignment]
    Field = None  # type: ignore[misc, assignment]
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "1.0"
DESKTOP_SERVICE_PROTOCOL_VERSION = 1
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"1.0"})

# Outbound event types emitted by KrythService for frontend clients.
EVENT_BROWSER_ACTION_REQUEST = "browser_action_request"
EVENT_BROWSER_ACTION_RESPONSE = "browser_action_response"
EVENT_COMPUTER_ACTION_REQUEST = "computer_action_request"
EVENT_COMPUTER_ACTION_RESPONSE = "computer_action_response"


def count_diff_lines(diff_text: str) -> tuple[int, int]:
    """Count added and removed lines in a unified diff string."""
    additions = 0
    deletions = 0
    for line in diff_text.splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return additions, deletions


@dataclass(frozen=True)
class FileDiffAttachment:
    """Typed file diff attachment for desktop diff review and TUI."""

    path: str
    diff: str
    is_new_file: bool = False
    additions: int = 0
    deletions: int = 0
    original_content: str = ""
    modified_content: str = ""
    type: str = "file_diff"

    @classmethod
    def from_diff(
        cls,
        path: str,
        diff: str,
        *,
        is_new_file: bool = False,
        original_content: str = "",
        modified_content: str = "",
    ) -> "FileDiffAttachment":
        additions, deletions = count_diff_lines(diff)
        return cls(
            path=path,
            diff=diff,
            is_new_file=is_new_file,
            additions=additions,
            deletions=deletions,
            original_content=original_content,
            modified_content=modified_content,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "path": self.path,
            "diff": self.diff,
            "is_new_file": self.is_new_file,
            "additions": self.additions,
            "deletions": self.deletions,
            "original_content": self.original_content,
            "modified_content": self.modified_content,
        }


@dataclass(frozen=True)
class TerminalOutputAttachment:
    """Typed terminal execution output attachment for desktop/TUI viewports."""

    call_id: str
    command: str
    output: str
    exit_code: int | None = None
    cwd: str | None = None
    truncated: bool = False
    type: str = "terminal_output"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "call_id": self.call_id,
            "command": self.command,
            "output": self.output,
            "exit_code": self.exit_code,
            "cwd": self.cwd,
            "truncated": self.truncated,
        }


def is_compatible_protocol(version: str | None) -> bool:
    if version is None:
        return True
    return version in SUPPORTED_PROTOCOL_VERSIONS


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "__dict__"):
        return value.__dict__
    return str(value)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class CommandRequest:
    """Inbound command sent from a frontend client to KrythService."""

    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "protocol": PROTOCOL_VERSION,
            "type": self.type,
            "payload": self.payload,
        }
        if self.id is not None:
            result["id"] = self.id
        return result


@dataclass(frozen=True)
class BridgeEvent:
    """Outbound structured event emitted by KrythService."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    timestamp: str = field(default_factory=utc_now_iso)
    request_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "protocol": PROTOCOL_VERSION,
            "type": self.type,
            "seq": self.seq,
            "timestamp": self.timestamp,
            "data": self.data,
        }
        if self.request_id is not None:
            result["request_id"] = self.request_id
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, default=_json_default)


def make_event(
    event_type: str,
    data: dict[str, Any] | None = None,
    *,
    seq: int = 0,
    request_id: str | None = None,
) -> BridgeEvent:
    return BridgeEvent(
        type=event_type,
        data=data or {},
        seq=seq,
        request_id=request_id,
    )


def parse_command(raw: str | dict[str, Any]) -> CommandRequest:
    """Parse a JSON line or dict into a validated CommandRequest."""
    if isinstance(raw, str):
        parsed = json.loads(raw)
    else:
        parsed = raw

    if not isinstance(parsed, dict):
        raise ValueError("Command message must be a JSON object.")

    cmd_type = parsed.get("type")
    if not isinstance(cmd_type, str) or not cmd_type.strip():
        raise ValueError("Command message requires a non-empty string 'type'.")

    payload = parsed.get("payload")
    if payload is None:
        # Also allow flat fields for convenience by non-payload callers.
        payload = {
            k: v
            for k, v in parsed.items()
            if k not in {"type", "id", "protocol", "payload"}
        }
    elif not isinstance(payload, dict):
        raise ValueError("Command 'payload' must be a JSON object.")

    req_id = parsed.get("id")
    if req_id is not None and not isinstance(req_id, str):
        req_id = str(req_id)

    return CommandRequest(type=cmd_type.strip(), payload=payload, id=req_id)

if BaseModel is not None:
    class CommandRequestModel(BaseModel):
        """Pydantic model for an inbound command envelope."""

        protocol: str = PROTOCOL_VERSION
        type: str
        payload: dict[str, Any] = Field(default_factory=dict)
        id: str | None = None

    class BridgeEventModel(BaseModel):
        """Pydantic model for an outbound event envelope."""

        protocol: str = PROTOCOL_VERSION
        type: str
        data: dict[str, Any] = Field(default_factory=dict)
        seq: int = 0
        timestamp: str = Field(default_factory=utc_now_iso)
        request_id: str | None = None

    # Convenience aliases matching the historical dataclass names.
    CommandRequestPydantic = CommandRequestModel
    BridgeEventPydantic = BridgeEventModel
