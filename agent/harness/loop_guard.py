"""Action-loop and error-spiral breaker.

A compact model often repeats the same failing call, or alternates between
two broken approaches. The guard keeps a short rolling window of call
fingerprints and error signatures, and reports a spiral so the agent loop can
compact the noise and force a different approach.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import dataclass
from typing import Any


def _stable(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, default=str)[:16_000]
    except (TypeError, ValueError):
        return str(value)[:16_000]


def call_fingerprint(name: str, arguments: dict[str, Any] | None) -> str:
    payload = f"{name}:{_stable(arguments or {})}"
    return hashlib.sha1(payload.encode("utf-8", "ignore")).hexdigest()


def error_signature(error: str | None) -> str:
    text = (error or "").strip()
    # Line numbers move between attempts; the message is what repeats.
    normalized = " ".join(text.split())[:400]
    return hashlib.sha1(normalized.encode("utf-8", "ignore")).hexdigest()


@dataclass(frozen=True)
class LoopVerdict:
    reason: str
    message: str
    attempts: int


class ActionLoopGuard:
    """Detects repeated identical calls and oscillating error signatures."""

    def __init__(self, window: int = 8, max_repeats: int = 2) -> None:
        self.window = window
        self.max_repeats = max_repeats
        self.breaks = 0
        self._calls: deque[tuple[str, str]] = deque(maxlen=window)
        self._errors: deque[str] = deque(maxlen=window)
        self._pending: dict[str, str] = {}

    def reset(self) -> None:
        self._calls.clear()
        self._errors.clear()
        self._pending.clear()

    def note_break(self) -> None:
        """Record that the loop was interrupted and the guard reset."""
        self.breaks += 1
        self.reset()

    def record_call(self, name: str, arguments: dict[str, Any] | None) -> str:
        key = call_fingerprint(name, arguments)
        self._pending[key] = str(name or "")
        self._calls.append((str(name or ""), key))
        return key

    def record_result(self, *, success: bool, error: str | None) -> None:
        if success:
            return
        if error:
            self._errors.append(error_signature(error))

    def verdict(self) -> LoopVerdict | None:
        if not self._calls:
            return None

        last_name, last_key = self._calls[-1]
        repeats = sum(1 for _name, key in self._calls if key == last_key)
        if repeats >= self.max_repeats:
            return LoopVerdict(
                reason="repeated_failing_call",
                message=(
                    f"The tool call `{last_name}` was repeated {repeats} times with "
                    "identical arguments and kept failing. Repeating it will fail "
                    "again. Change the approach: re-read the file, narrow the "
                    "`old_string`, or use a different tool."
                ),
                attempts=repeats,
            )

        if len(self._errors) >= 4:
            recent = list(self._errors)[-4:]
            if recent[0] == recent[2] and recent[1] == recent[3] and recent[0] != recent[1]:
                return LoopVerdict(
                    reason="oscillating_errors",
                    message=(
                        "The last four attempts alternate between the same two "
                        "errors. This is an oscillation, not progress. Diagnose the "
                        "root cause (read the file and the error source) before the "
                        "next write."
                    ),
                    attempts=4,
                )

        return None


def reflection_prompt(verdict: LoopVerdict) -> str:
    return (
        "# Loop Breaker: change the approach\n\n"
        f"{verdict.message}\n\n"
        "Before the next tool call:\n"
        "1. State in one line what the real root cause is.\n"
        "2. Read the exact current file or error source.\n"
        "3. Take a different action than the one that failed.\n"
    )


__all__ = [
    "ActionLoopGuard",
    "LoopVerdict",
    "call_fingerprint",
    "error_signature",
    "reflection_prompt",
]
