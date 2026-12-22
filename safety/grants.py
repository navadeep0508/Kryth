"""Workspace-scoped, expiring permission grants.

A grant is the durable form of the UI's "allow for session" action. It is
scoped to one workspace, one tool, and one exact action signature (command,
arguments and resolved paths), and it expires. Nothing here can grant CRITICAL
operations: the approval layer denies those before grants are consulted.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


def _default_path() -> Path:
    try:
        from config.loader import get_data_dir

        return Path(get_data_dir()) / "permissions.json"
    except Exception:  # pragma: no cover
        return Path("kryth-permissions.json")


@dataclass(frozen=True)
class PermissionGrant:
    """One durable permission decision."""

    id: str
    tool: str
    signature: str
    workspace: str
    created_at: float
    expires_at: float
    risk_level: str = "medium"

    def is_expired(self, now: float | None = None) -> bool:
        return (now if now is not None else time.time()) >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PermissionGrant":
        return cls(
            id=str(data["id"]),
            tool=str(data["tool"]),
            signature=str(data["signature"]),
            workspace=str(data["workspace"]),
            created_at=float(data["created_at"]),
            expires_at=float(data["expires_at"]),
            risk_level=str(data.get("risk_level") or "medium"),
        )


class PermissionStore:
    """Persisted grants, keyed by (workspace, tool, signature)."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        ttl_seconds: float = 8 * 60 * 60,
    ) -> None:
        self.path = Path(path) if path is not None else _default_path()
        self.ttl_seconds = float(ttl_seconds)
        self._grants: dict[str, PermissionGrant] = {}
        self._loaded = False

    # -- persistence -----------------------------------------------------

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for item in data.get("grants", []):
                try:
                    grant = PermissionGrant.from_dict(item)
                except (KeyError, TypeError, ValueError):
                    continue
                self._grants[grant.id] = grant
        except (OSError, json.JSONDecodeError):
            self._grants = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "grants": [grant.to_dict() for grant in self._grants.values()],
            }
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
            if os.name != "nt":
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    pass
        except OSError:
            pass

    # -- queries ---------------------------------------------------------

    @staticmethod
    def _workspace_key(workspace: str | Path) -> str:
        try:
            return os.path.normcase(str(Path(workspace).resolve()))
        except (OSError, RuntimeError):
            return os.path.normcase(str(workspace))

    def prune_expired(self, now: float | None = None) -> int:
        self._load()
        moment = now if now is not None else time.time()
        expired = [gid for gid, grant in self._grants.items() if grant.is_expired(moment)]
        for gid in expired:
            self._grants.pop(gid, None)
        if expired:
            self._save()
        return len(expired)

    def is_granted(
        self,
        *,
        tool: str,
        signature: str,
        workspace: str | Path,
    ) -> bool:
        self._load()
        self.prune_expired()
        workspace_key = self._workspace_key(workspace)
        for grant in self._grants.values():
            if (
                grant.tool == tool
                and grant.signature == signature
                and self._workspace_key(grant.workspace) == workspace_key
            ):
                return True
        return False

    def grant(
        self,
        *,
        tool: str,
        signature: str,
        workspace: str | Path,
        risk_level: str = "medium",
        ttl_seconds: float | None = None,
    ) -> PermissionGrant:
        self._load()
        now = time.time()
        ttl = self.ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        grant = PermissionGrant(
            id=uuid.uuid4().hex,
            tool=tool,
            signature=signature,
            workspace=str(Path(workspace).resolve()),
            created_at=now,
            expires_at=now + ttl,
            risk_level=risk_level,
        )
        self._grants[grant.id] = grant
        self.prune_expired(now)
        self._save()
        return grant

    def revoke_workspace(self, workspace: str | Path) -> int:
        self._load()
        key = self._workspace_key(workspace)
        doomed = [
            gid for gid, grant in self._grants.items()
            if self._workspace_key(grant.workspace) == key
        ]
        for gid in doomed:
            self._grants.pop(gid, None)
        if doomed:
            self._save()
        return len(doomed)

    def revoke_all(self) -> int:
        self._load()
        count = len(self._grants)
        self._grants.clear()
        self._save()
        return count

    def list(self) -> list[PermissionGrant]:
        self._load()
        self.prune_expired()
        return list(self._grants.values())


__all__ = ["PermissionGrant", "PermissionStore"]
