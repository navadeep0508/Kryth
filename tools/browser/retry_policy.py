"""Bounded retry policy for KRYTH browser tasks (Phase 7.1)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass
class RetryPolicy:
    max_retries: int = 3
    base_delay: float = 0.5
    max_delay: float = 8.0
    multiplier: float = 2.0

    def delay_for(self, attempt: int) -> float:
        delay = self.base_delay * (self.multiplier ** max(0, attempt - 1))
        return min(delay, self.max_delay)

    def eligible(self, action: str, *, consequential: bool, uncertain: bool,
                 auth_required: bool, approval_pending: bool) -> bool:
        if uncertain and consequential:
            return False
        if consequential:
            return False
        if auth_required or approval_pending:
            return False
        lowered = action.lower()
        if lowered in {"purchase", "submit", "send_message", "pay", "delete"}:
            return False
        return True

    def sleep(self, attempt: int, cancel_check: Any = None) -> bool:
        """Sleep with backoff; return False if cancelled."""
        delay = self.delay_for(attempt)
        end = time.time() + delay
        while time.time() < end:
            if cancel_check is not None and cancel_check():
                return False
            time.sleep(min(0.1, end - time.time()))
        return True


__all__ = ["RetryPolicy"]
