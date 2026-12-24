"""Regression tests for ActionLoopGuard so successful calls never trigger repeated_failing_call."""

from __future__ import annotations

from agent.harness.loop_guard import ActionLoopGuard


def test_successful_repeated_reads_never_trigger_loop_breaker() -> None:
    guard = ActionLoopGuard(window=8, max_repeats=2)
    for _ in range(5):
        guard.record_call("read", {"path": "app.py"})
        guard.record_result(success=True, error=None)
        assert guard.verdict() is None


def test_mutating_success_clears_prior_read_failure() -> None:
    guard = ActionLoopGuard(window=8, max_repeats=2)
    guard.record_call("read", {"path": "new.py"})
    guard.record_result(success=False, error="File not found")
    assert guard.verdict() is None

    guard.record_call("write", {"path": "new.py", "content": "x = 1\n"})
    guard.record_result(success=True, error=None)
    assert guard.verdict() is None

    guard.record_call("read", {"path": "new.py"})
    guard.record_result(success=True, error=None)
    assert guard.verdict() is None


def test_genuinely_repeated_failing_call_triggers_breaker() -> None:
    guard = ActionLoopGuard(window=8, max_repeats=2)
    guard.record_call("edit", {"path": "app.py", "old_string": "x", "new_string": "y"})
    guard.record_result(success=False, error="old_string not found")
    assert guard.verdict() is None

    guard.record_call("edit", {"path": "app.py", "old_string": "x", "new_string": "y"})
    guard.record_result(success=False, error="old_string not found")
    verdict = guard.verdict()
    assert verdict is not None
    assert verdict.reason == "repeated_failing_call"


def test_oscillating_errors_trigger_breaker() -> None:
    guard = ActionLoopGuard(window=8, max_repeats=3)
    for err in ("Error A", "Error B", "Error A", "Error B"):
        guard.record_call("bash", {"command": f"echo {err}"})
        guard.record_result(success=False, error=err)
    verdict = guard.verdict()
    assert verdict is not None
    assert verdict.reason == "oscillating_errors"
