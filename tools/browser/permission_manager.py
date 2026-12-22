"""Unified browser permission & approval service for KRYTH Browser 3.0.

Part 9 of the KRYTH Browser 3.0 spec asks for a *single* reusable
permission manager instead of per-action permission logic. This module
provides that service:

* Risk levels (LOW / MEDIUM / HIGH / CRITICAL) with sensible defaults.
* Permission scopes (once / task / site / until_revoked).
* A decision function that combines risk level, scope and the user's
  granted permissions.
* Integration hooks for the existing :class:`safety.approval.ApprovalManager`
  so browser permissions reuse the same approval authority.

The manager is intentionally dependency-free and pure-Python so it can be
unit-tested without the desktop, browser dispatcher or LLM runtime.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Awaitable

from safety.approval import is_credential_path


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PermissionScope(str, Enum):
    ONCE = "once"
    TASK = "task"
    SITE = "site"
    UNTIL_REVOKED = "until_revoked"


class PermissionDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    NEEDS_CONFIRMATION = "needs_confirmation"


# Default risk level for well-known browser action classes.
_ACTION_RISK: dict[str, RiskLevel] = {
    # LOW
    "navigate": RiskLevel.LOW,
    "open_or_navigate": RiskLevel.LOW,
    "back": RiskLevel.LOW,
    "forward": RiskLevel.LOW,
    "reload": RiskLevel.LOW,
    "scroll": RiskLevel.LOW,
    "read_state": RiskLevel.LOW,
    "snapshot": RiskLevel.LOW,
    "screenshot": RiskLevel.LOW,
    "extract_text": RiskLevel.LOW,
    "extract_links": RiskLevel.LOW,
    "extract_tables": RiskLevel.LOW,
    "list_tabs": RiskLevel.LOW,
    "inspect_element": RiskLevel.LOW,
    # MEDIUM
    "click": RiskLevel.MEDIUM,
    "type": RiskLevel.MEDIUM,
    "fill": RiskLevel.MEDIUM,
    "select_option": RiskLevel.MEDIUM,
    "check": RiskLevel.MEDIUM,
    "uncheck": RiskLevel.MEDIUM,
    "hover": RiskLevel.MEDIUM,
    "focus": RiskLevel.MEDIUM,
    "upload_file": RiskLevel.MEDIUM,
    "download_file": RiskLevel.MEDIUM,
    # HIGH
    "submit_form": RiskLevel.HIGH,
    "send_message": RiskLevel.HIGH,
    "publish_content": RiskLevel.HIGH,
    "modify_account": RiskLevel.HIGH,
    "delete_record": RiskLevel.HIGH,
    # CRITICAL
    "payment": RiskLevel.CRITICAL,
    "purchase": RiskLevel.CRITICAL,
    "financial_transaction": RiskLevel.CRITICAL,
    "security_setting_change": RiskLevel.CRITICAL,
    "irreversible_action": RiskLevel.CRITICAL,
}


@dataclass
class PermissionGrant:
    """A recorded user grant."""

    grant_id: str
    action: str
    scope: PermissionScope
    risk_level: RiskLevel
    site: str | None = None
    task_id: str | None = None
    created_at: float = field(default_factory=time.time)
    expires_at: float | None = None
    revoked: bool = False

    def is_valid(self, *, now: float | None = None, site: str | None = None,
                 task_id: str | None = None) -> bool:
        t = now if now is not None else time.time()
        if self.revoked:
            return False
        if self.expires_at is not None and t >= self.expires_at:
            return False
        if self.scope == PermissionScope.SITE and site is not None and self.site != site:
            return False
        if self.scope == PermissionScope.TASK and task_id is not None and self.task_id != task_id:
            return False
        if self.scope == PermissionScope.ONCE:
            # One-time grants are consumed on first use; validity tracked by caller.
            return True
        return True


@dataclass
class PermissionRequest:
    """A request to perform a permission-gated action."""

    action: str
    risk_level: RiskLevel | None = None
    site: str | None = None
    task_id: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    tab_id: str | None = None


@dataclass
class PermissionResult:
    decision: PermissionDecision
    reason: str
    grant: PermissionGrant | None = None
    requires_user_input: bool = False


class BrowserPermissionManager:
    """Unified permission service for browser actions."""

    def __init__(
        self,
        *,
        confirmation_callback: Callable[[PermissionRequest], Awaitable[bool]] | None = None,
        default_scope: PermissionScope = PermissionScope.ONCE,
        approval_manager: Any = None,
    ) -> None:
        self._grants: list[PermissionGrant] = []
        self._confirmation_callback = confirmation_callback
        self._default_scope = default_scope
        self.approval_manager = approval_manager

    def set_approval_manager(self, approval_manager: Any) -> None:
        """Share the backend task authorization with browser permission checks."""
        self.approval_manager = approval_manager

    def set_confirmation_callback(
        self,
        callback: Callable[[PermissionRequest], Awaitable[bool]] | None,
    ) -> None:
        """Install (or clear) the bridge-backed confirmation callback."""
        self._confirmation_callback = callback

    # ------------------------------------------------------------------ risk
    @staticmethod
    def risk_for(action: str, params: dict[str, Any] | None = None) -> RiskLevel:
        action = (action or "").strip().lower()
        if action in _ACTION_RISK:
            return _ACTION_RISK[action]
        # Heuristics for unknown actions.
        lowered = action
        if any(tok in lowered for tok in ("payment", "purchase", "checkout", "transfer")):
            return RiskLevel.CRITICAL
        if any(tok in lowered for tok in ("delete", "remove", "send", "publish", "submit")):
            return RiskLevel.HIGH
        if any(tok in lowered for tok in ("upload", "download", "fill", "type")):
            return RiskLevel.MEDIUM
        return RiskLevel.LOW

    # --------------------------------------------------------------- grants
    def grant(
        self,
        action: str,
        scope: PermissionScope,
        *,
        risk_level: RiskLevel | None = None,
        site: str | None = None,
        task_id: str | None = None,
        ttl_seconds: float | None = None,
    ) -> PermissionGrant:
        rl = risk_level or self.risk_for(action)
        grant = PermissionGrant(
            grant_id=f"pg-{uuid.uuid4().hex[:10]}",
            action=action,
            scope=scope,
            risk_level=rl,
            site=site,
            task_id=task_id,
            expires_at=(time.time() + ttl_seconds) if ttl_seconds else None,
        )
        self._grants.append(grant)
        return grant

    def revoke(self, grant_id: str) -> bool:
        for g in self._grants:
            if g.grant_id == grant_id:
                g.revoked = True
                return True
        return False

    def revoke_all(self, *, site: str | None = None, task_id: str | None = None) -> int:
        n = 0
        for g in self._grants:
            if g.revoked:
                continue
            if site is not None and g.site != site:
                continue
            if task_id is not None and g.task_id != task_id:
                continue
            g.revoked = True
            n += 1
        return n

    def grants(self) -> list[PermissionGrant]:
        return list(self._grants)

    # --------------------------------------------------------------- decision
    def _matching_grant(self, req: PermissionRequest) -> PermissionGrant | None:
        rl = req.risk_level or self.risk_for(req.action)
        for g in reversed(self._grants):
            if g.revoked:
                continue
            if g.action != req.action and g.action != "*":
                continue
            if g.risk_level != rl:
                continue
            if not g.is_valid(site=req.site, task_id=req.task_id):
                continue
            # Scope checks.
            if g.scope == PermissionScope.ONCE:
                # One-time grants are consumed on use; treat as valid once.
                pass
            if g.scope == PermissionScope.TASK and req.task_id is not None and g.task_id != req.task_id:
                continue
            if g.scope == PermissionScope.SITE and req.site is not None and g.site != req.site:
                continue
            return g
        return None

    def _consume_one_time(self, grant: PermissionGrant) -> None:
        if grant.scope == PermissionScope.ONCE:
            grant.revoked = True

    async def check(self, req: PermissionRequest) -> PermissionResult:
        """Decide whether *req* is allowed.

        CRITICAL risk always requires confirmation (never auto-allowed) and
        is never granted by a stored grant of lower scope unless explicitly
        granted at CRITICAL level.
        """
        rl = req.risk_level or self.risk_for(req.action)

        # Credential-bearing browser actions always need confirmation.
        params = req.params or {}
        for v in params.values():
            if isinstance(v, str) and is_credential_path(v):
                return await self._confirm(req, rl)

        # CRITICAL never auto-approved.
        if rl == RiskLevel.CRITICAL:
            grant = self._matching_grant(req)
            if grant is not None and grant.risk_level == RiskLevel.CRITICAL:
                self._consume_one_time(grant)
                return PermissionResult(
                    decision=PermissionDecision.ALLOW,
                    reason="Granted (critical, scoped).",
                    grant=grant,
                )
            return await self._confirm(req, rl)

        grant = self._matching_grant(req)
        if grant is not None:
            self._consume_one_time(grant)
            return PermissionResult(
                decision=PermissionDecision.ALLOW,
                reason=f"Granted via {grant.scope.value} scope.",
                grant=grant,
            )

        # LOW risk routine actions may be auto-allowed without a prompt.
        if rl == RiskLevel.LOW:
            return PermissionResult(
                decision=PermissionDecision.ALLOW,
                reason="Low-risk routine action auto-allowed.",
            )

        # Within an authorized task, routine interactions (click, type, fill,
        # select, hover, download) execute autonomously like the main browser
        # tool. Uploading private files stays behind a confirmation gate.
        if (
            rl == RiskLevel.MEDIUM
            and req.action not in {"upload_file"}
            and self.approval_manager is not None
            and getattr(
                self.approval_manager, "has_active_task_authorization", lambda: False
            )()
        ):
            return PermissionResult(
                decision=PermissionDecision.ALLOW,
                reason="Routine browser interaction auto-allowed for the authorized task.",
            )

        return await self._confirm(req, rl)

    async def _confirm(self, req: PermissionRequest, rl: RiskLevel) -> PermissionResult:
        if self._confirmation_callback is None:
            return PermissionResult(
                decision=PermissionDecision.DENY,
                reason="No confirmation channel available; failing closed.",
                requires_user_input=False,
            )
        try:
            approved = await self._confirmation_callback(req)
        except Exception:
            approved = False
        if approved:
            # Record an implicit one-time grant.
            g = self.grant(
                req.action,
                PermissionScope.ONCE,
                risk_level=rl,
                site=req.site,
                task_id=req.task_id,
            )
            return PermissionResult(
                decision=PermissionDecision.ALLOW,
                reason="Approved by user.",
                grant=g,
            )
        return PermissionResult(
            decision=PermissionDecision.DENY,
            reason="Rejected by user.",
            requires_user_input=True,
        )

    # --------------------------------------------------------------- helpers
    def clear_task(self, task_id: str) -> int:
        return self.revoke_all(task_id=task_id)

    def clear_site(self, site: str) -> int:
        return self.revoke_all(site=site)


__all__ = [
    "RiskLevel",
    "PermissionScope",
    "PermissionDecision",
    "PermissionGrant",
    "PermissionRequest",
    "PermissionResult",
    "BrowserPermissionManager",
    "risk_for" if False else "BrowserPermissionManager",
]
# tidy __all__
__all__ = [
    "RiskLevel",
    "PermissionScope",
    "PermissionDecision",
    "PermissionGrant",
    "PermissionRequest",
    "PermissionResult",
    "BrowserPermissionManager",
]
