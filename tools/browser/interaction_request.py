"""Typed human-in-the-loop request/response foundation for KRYTH Browser 3.0.

This module defines a single, reusable request/response mechanism for all
browser-related human assistance flows (approval, Google authorization, OTP,
MFA, CAPTCHA, file selection, manual interaction, clarification). It is
pure data + a small in-memory registry and deliberately avoids any
transport or UI concerns; callers wire the registry to the bridge event
system or a frontend callback.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable


class InteractionRequestType(str, Enum):
    APPROVAL = "approval"
    GOOGLE_AUTHORIZATION = "google_authorization"
    OTP = "otp"
    MFA = "mfa"
    CAPTCHA = "captcha"
    FILE_SELECTION = "file_selection"
    MANUAL_BROWSER_INTERACTION = "manual_browser_interaction"
    CLARIFICATION = "clarification"


class InteractionStatus(str, Enum):
    PENDING = "pending"
    RESPONDED = "responded"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


@dataclass
class BrowserInteractionRequest:
    request_id: str
    task_id: str
    request_type: InteractionRequestType
    title: str
    description: str
    tab_id: str | None = None
    current_url: str | None = None
    required_input_type: str | None = None  # "text", "code", "file", "boolean", None
    created_at: float = field(default_factory=time.time)
    expires_at: float | None = None
    status: InteractionStatus = InteractionStatus.PENDING
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_expired(self, now: float | None = None) -> bool:
        t = now if now is not None else time.time()
        return self.expires_at is not None and t >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "task_id": self.task_id,
            "request_type": self.request_type.value,
            "title": self.title,
            "description": self.description,
            "tab_id": self.tab_id,
            "current_url": self.current_url,
            "required_input_type": self.required_input_type,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "status": self.status.value,
            "metadata": self.metadata,
        }


@dataclass
class BrowserInteractionResponse:
    request_id: str
    status: InteractionStatus
    value: Any = None  # user-supplied value; never logged/persisted by callers
    responded_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)


class BrowserInteractionRegistry:
    """In-memory registry of pending human-interaction requests."""

    def __init__(self) -> None:
        self._requests: dict[str, BrowserInteractionRequest] = {}
        self._futures: dict[str, asyncio.Future[BrowserInteractionResponse]] = {}
        self._emit: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None

    def set_emitter(self, emit: Callable[[str, dict[str, Any]], Awaitable[None]] | None) -> None:
        self._emit = emit

    async def create_request(
        self,
        *,
        task_id: str,
        request_type: InteractionRequestType,
        title: str,
        description: str,
        tab_id: str | None = None,
        current_url: str | None = None,
        required_input_type: str | None = None,
        ttl_seconds: float | None = 300.0,
        metadata: dict[str, Any] | None = None,
    ) -> BrowserInteractionRequest:
        req = BrowserInteractionRequest(
            request_id=f"bir-{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            request_type=request_type,
            title=title,
            description=description,
            tab_id=tab_id,
            current_url=current_url,
            required_input_type=required_input_type,
            expires_at=(time.time() + ttl_seconds) if ttl_seconds else None,
            metadata=dict(metadata or {}),
        )
        self._requests[req.request_id] = req
        loop = asyncio.get_event_loop()
        self._futures[req.request_id] = loop.create_future()
        if self._emit is not None:
            try:
                await self._emit("browser_user_interaction_required", req.to_dict())
            except Exception:
                pass
        return req

    def get_request(self, request_id: str) -> BrowserInteractionRequest | None:
        return self._requests.get(request_id)

    async def await_response(
        self, request_id: str, *, timeout: float | None = None
    ) -> BrowserInteractionResponse | None:
        fut = self._futures.get(request_id)
        if fut is None:
            return None
        req = self._requests.get(request_id)
        limit = timeout if timeout is not None else (req.expires_at - time.time() if req and req.expires_at else 300.0)
        limit = max(0.1, float(limit))
        try:
            resp = await asyncio.wait_for(fut, timeout=limit)
            return resp
        except asyncio.TimeoutError:
            if req is not None:
                req.status = InteractionStatus.EXPIRED
            return None

    def respond(self, request_id: str, value: Any = None, *, status: InteractionStatus = InteractionStatus.RESPONDED) -> bool:
        req = self._requests.get(request_id)
        fut = self._futures.get(request_id)
        if req is None or fut is None or fut.done():
            return False
        if req.is_expired():
            req.status = InteractionStatus.EXPIRED
            return False
        req.status = status
        resp = BrowserInteractionResponse(request_id=request_id, status=status, value=value)
        try:
            fut.set_result(resp)
            return True
        except Exception:
            return False

    def cancel(self, request_id: str) -> bool:
        req = self._requests.get(request_id)
        fut = self._futures.get(request_id)
        if req is None:
            return False
        req.status = InteractionStatus.CANCELLED
        if fut is not None and not fut.done():
            try:
                fut.set_result(BrowserInteractionResponse(request_id=request_id, status=InteractionStatus.CANCELLED))
            except Exception:
                pass
        return True

    def cancel_all_for_task(self, task_id: str) -> int:
        n = 0
        for rid, req in list(self._requests.items()):
            if req.task_id == task_id and req.status == InteractionStatus.PENDING:
                if self.cancel(rid):
                    n += 1
        return n

    def pending_for_task(self, task_id: str) -> list[BrowserInteractionRequest]:
        return [r for r in self._requests.values() if r.task_id == task_id and r.status == InteractionStatus.PENDING]

    def cleanup(self) -> None:
        for rid in list(self._futures.keys()):
            self.cancel(rid)
        self._requests.clear()
        self._futures.clear()


__all__ = [
    "InteractionRequestType",
    "InteractionStatus",
    "BrowserInteractionRequest",
    "BrowserInteractionResponse",
    "BrowserInteractionRegistry",
]
