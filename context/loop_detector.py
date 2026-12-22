from collections import deque
from dataclasses import dataclass
import json
from typing import Any, Literal


@dataclass(frozen=True)
class LoopStatus:
    """Structured loop/thrashing inspection outcome."""

    level: Literal["none", "nudge", "circuit_breaker"]
    reason: str = ""
    message: str = ""
    signature: str = ""
    repeat_count: int = 0


class LoopDetector:

    def __init__(self):
        self.max_exact_repeats = 3
        self.max_cycle_length = 3
        self._history: deque[str] = deque(maxlen=20)
        self._error_history: deque[str] = deque(maxlen=20)
        # Parallel to `_error_history`: False marks a deterministic failure that
        # retrying cannot fix (a policy denial), so a repeat streak of those
        # stops the turn instead of being reported as thrashing.
        self._error_retryable: deque[bool] = deque(maxlen=20)
        self._error_timed_out: deque[bool] = deque(maxlen=20)

    @staticmethod
    def _canonical_args(args: Any) -> str:
        if isinstance(args, dict):
            try:
                return json.dumps(args, sort_keys=True, default=str, separators=(",", ":"))
            except Exception:
                return "|".join(f"{k}={args[k]}" for k in sorted(args.keys(), key=str))
        return str(args)

    def record_action(self, action_type: str, **details: Any):
        output = [action_type]

        if action_type == 'tool_call':
            output.append(str(details.get('tool_name', '')))
            args = details.get('args', {})
            output.append(self._canonical_args(args))

        elif action_type == 'response':
            output.append(str(details.get('text') or ''))

        signature = "|".join(output)
        self._history.append(signature)

        # Track consecutive identical errors when a tool result reports one.
        error = details.get('error') or details.get('result_error')
        if error:
            self.record_error(error)
        elif action_type in {'tool_error', 'error'}:
            self.record_error(details.get('message', ''))

    def record_error(
        self,
        error: Any,
        *,
        retryable: bool = True,
        timed_out: bool = False,
    ) -> None:
        """Record a consecutive tool/runtime error for thrashing detection."""
        normalized = " ".join(str(error or "").split())[:240]
        if normalized:
            self._error_history.append(normalized)
            self._error_retryable.append(bool(retryable))
            self._error_timed_out.append(bool(timed_out))

    def record_outcome(
        self,
        success: bool,
        error: Any = None,
        *,
        retryable: bool = True,
        timed_out: bool = False,
    ) -> None:
        """Update consecutive-error streak cleanly after a tool call finishes."""
        if not success:
            self.record_error(
                error or "Tool call failed",
                retryable=retryable,
                timed_out=timed_out,
            )
        else:
            # Break the consecutive error streak on any successful tool call.
            self._error_history.clear()
            self._error_retryable.clear()
            self._error_timed_out.clear()

    def _trailing_count(self, history: deque, signature: str) -> int:
        count = 0
        for item in reversed(history):
            if item == signature:
                count += 1
            else:
                break
        return count

    def inspect(self) -> LoopStatus:
        """Inspect action and error history for repeat #2 nudges and repeat #3 circuit breakers."""
        if len(self._history) >= 2:
            last_sig = self._history[-1]
            trailing = self._trailing_count(self._history, last_sig)
            if trailing >= self.max_exact_repeats:
                return LoopStatus(
                    level="circuit_breaker",
                    reason="repeated_tool_call",
                    signature=last_sig,
                    repeat_count=trailing,
                    message=(
                        "Circuit breaker: the same action was repeated "
                        f"{trailing} times ({last_sig}). Execution halted and "
                        "rolled back to the last shadow-git checkpoint."
                    ),
                )
            if trailing >= 2:
                return LoopStatus(
                    level="nudge",
                    reason="repeated_tool_call",
                    signature=last_sig,
                    repeat_count=trailing,
                    message=(
                        "Strategy-pivot nudge: the same action was repeated "
                        f"{trailing} times ({last_sig}). Stop repeating it and "
                        "try a fundamentally different approach."
                    ),
                )

            # Cycle detection across alternating calls.
            if len(self._history) >= self.max_cycle_length * 2:
                history = list(self._history)
                for cycle_len in range(2, min(self.max_cycle_length + 1, len(history) // 2 + 1)):
                    recent = history[-cycle_len * 2:]
                    if recent[:cycle_len] == recent[cycle_len:]:
                        if len(history) >= cycle_len * 3 and history[-cycle_len * 3:-cycle_len * 2] == recent[:cycle_len]:
                            return LoopStatus(
                                level="circuit_breaker",
                                reason="repeating_cycle",
                                signature=f"cycle:{cycle_len}",
                                repeat_count=3,
                                message=(
                                    f"Circuit breaker: repeating cycle of length {cycle_len} detected "
                                    "3 times. Execution halted and rolled back to the last shadow-git checkpoint."
                                ),
                            )
                        return LoopStatus(
                            level="nudge",
                            reason="repeating_cycle",
                            signature=f"cycle:{cycle_len}",
                            repeat_count=2,
                            message=f"Detected repeating cycle of length: {cycle_len}",
                        )

        # Consecutive identical error detection.
        if len(self._error_history) >= 2:
            last_err = self._error_history[-1]
            trailing = self._trailing_count(self._error_history, last_err)
            trailing_retryable = list(self._error_retryable)[-trailing:]
            trailing_timed_out = list(self._error_timed_out)[-trailing:]
            # A policy denial is deterministic: the same call cannot start
            # succeeding, and the workspace was never mutated, so halting here
            # must not roll anything back.
            blocked_by_policy = bool(trailing_retryable) and not any(trailing_retryable)
            timed_out_streak = bool(trailing_timed_out) and all(trailing_timed_out)
            if trailing >= self.max_exact_repeats and blocked_by_policy:
                return LoopStatus(
                    level="circuit_breaker",
                    reason="policy_block",
                    signature=last_err,
                    repeat_count=trailing,
                    message=(
                        "Stopped: this operation is blocked by policy and cannot "
                        f"succeed as called ({last_err}). No workspace changes "
                        "were rolled back. Change the approach or ask the user to "
                        "adjust the mode/policy."
                    ),
                )
            if trailing >= self.max_exact_repeats and timed_out_streak:
                return LoopStatus(
                    level="circuit_breaker",
                    reason="repeated_timeout",
                    signature=last_err,
                    repeat_count=trailing,
                    message=(
                        f"Stopped: the command timed out {trailing} times in a row "
                        f"({last_err}). Workspace files were preserved without rollback."
                    ),
                )
            if trailing >= 2 and blocked_by_policy:
                return LoopStatus(
                    level="nudge",
                    reason="policy_block",
                    signature=last_err,
                    repeat_count=trailing,
                    message=(
                        "Policy block: this exact operation was already denied "
                        f"({last_err}). Retrying it will be denied again. Change "
                        "the approach or ask the user to adjust the mode/policy."
                    ),
                )
            if trailing >= self.max_exact_repeats:
                return LoopStatus(
                    level="circuit_breaker",
                    reason="repeated_error",
                    signature=last_err,
                    repeat_count=trailing,
                    message=(
                        "Circuit breaker: the same error occurred "
                        f"{trailing} times ({last_err}). Execution halted and "
                        "rolled back to the last shadow-git checkpoint."
                    ),
                )
            if trailing >= 2:
                return LoopStatus(
                    level="nudge",
                    reason="repeated_error",
                    signature=last_err,
                    repeat_count=trailing,
                    message=(
                        "Strategy-pivot nudge: the same error occurred "
                        f"{trailing} times ({last_err}). Diagnose the root cause "
                        "and switch strategy instead of retrying."
                    ),
                )

        return LoopStatus(level="none")

    def check_for_loop(self) -> str | None:
        status = self.inspect()
        return status.message if status.level != "none" else None