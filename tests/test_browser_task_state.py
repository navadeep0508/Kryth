from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.browser.task_state import (
    BrowserTask,
    BrowserTaskManager,
    BrowserTaskState,
    BrowserTaskStep,
    InvalidTransitionError,
    all_states,
    is_allowed_transition,
)


def test_all_states_present():
    states = {s.value for s in all_states()}
    expected = {
        "created", "running", "authentication_required", "otp_required",
        "captcha_required", "approval_required", "waiting_for_user",
        "verifying", "recovering", "paused", "completed", "failed", "cancelled",
    }
    assert states == expected


def test_valid_transition_created_to_running():
    t = BrowserTask(task_id="t1", goal="g")
    t.transition(BrowserTaskState.RUNNING)
    assert t.state == BrowserTaskState.RUNNING


def test_invalid_transition_created_to_completed():
    t = BrowserTask(task_id="t1", goal="g")
    with pytest.raises(InvalidTransitionError):
        t.transition(BrowserTaskState.COMPLETED)


def test_terminal_state_cannot_transition():
    t = BrowserTask(task_id="t1", goal="g")
    t.transition(BrowserTaskState.RUNNING)
    t.transition(BrowserTaskState.COMPLETED)
    with pytest.raises(InvalidTransitionError):
        t.transition(BrowserTaskState.RUNNING)


def test_failed_can_recover():
    t = BrowserTask(task_id="t1", goal="g")
    t.transition(BrowserTaskState.RUNNING)
    t.transition(BrowserTaskState.FAILED, reason="boom")
    assert t.state == BrowserTaskState.FAILED
    t.transition(BrowserTaskState.RECOVERING)
    assert t.state == BrowserTaskState.RECOVERING


def test_is_allowed_transition_helper():
    assert is_allowed_transition(BrowserTaskState.CREATED, BrowserTaskState.RUNNING)
    assert not is_allowed_transition(BrowserTaskState.CREATED, BrowserTaskState.COMPLETED)


def test_record_step_and_has_executed():
    t = BrowserTask(task_id="t1", goal="g")
    step = BrowserTaskStep(index=0, action="navigate", params={"url": "https://x"}, succeeded=True)
    t.record_step(step)
    assert t.last_successful_action == "navigate"
    assert t.has_executed("navigate", {"url": "https://x"})
    assert not t.has_executed("navigate", {"url": "https://y"})
    assert not t.has_executed("click", {})


def test_resume_excludes_executed():
    t = BrowserTask(task_id="t1", goal="g")
    t.pending_steps = ["navigate:{}", "click:{}"]
    t.executed_action_keys.add("navigate:{}")
    remaining = t.resume_plan()
    assert remaining == ["click:{}"]


def test_checkpoint_scrubs_secrets():
    t = BrowserTask(task_id="t1", goal="g")
    t.task_data = {"password": "secret123", "api_key": "sk-xxx", "note": "ok"}
    t.pending_permission = {"otp": "123456", "token": "abc", "safe": "x"}
    cp = t.build_checkpoint()
    assert "password" not in cp["task_data"]
    assert "api_key" not in cp["task_data"]
    assert cp["task_data"]["note"] == "ok"
    assert "otp" not in (cp.get("pending_permission") or {})
    assert "token" not in (cp.get("pending_permission") or {})
    assert (cp.get("pending_permission") or {}).get("safe") == "x"


def test_apply_checkpoint_roundtrip():
    t = BrowserTask(task_id="t1", goal="original goal")
    t.transition(BrowserTaskState.RUNNING)
    t.current_url = "https://example.com"
    t.pending_steps = ["a", "b"]
    t.executed_action_keys = {"a:{}"}
    cp = t.build_checkpoint()
    t2 = BrowserTask(task_id="x", goal="y")
    t2.apply_checkpoint(cp)
    assert t2.task_id == "t1"
    assert t2.goal == "original goal"
    assert t2.state == BrowserTaskState.RUNNING
    assert t2.current_url == "https://example.com"
    assert t2.pending_steps == ["a", "b"]
    assert t2.has_executed("a", {})


def test_from_dict_roundtrip():
    t = BrowserTask(task_id="t1", goal="g")
    t.transition(BrowserTaskState.RUNNING)
    d = t.to_dict()
    t2 = BrowserTask.from_dict(d)
    assert t2.task_id == "t1"
    assert t2.state == BrowserTaskState.RUNNING


def test_manager_persist_and_load(tmp_path):
    mgr = BrowserTaskManager(storage_dir=tmp_path)
    t = mgr.create("goal", backend="internal")
    t.transition(BrowserTaskState.RUNNING)
    t.current_url = "https://x"
    mgr.save(t)
    # new manager loads from disk
    mgr2 = BrowserTaskManager(storage_dir=tmp_path)
    loaded = mgr2.load(t.task_id)
    assert loaded is not None
    assert loaded.state == BrowserTaskState.RUNNING
    assert loaded.current_url == "https://x"


def test_manager_load_all(tmp_path):
    mgr = BrowserTaskManager(storage_dir=tmp_path)
    a = mgr.create("goal a")
    b = mgr.create("goal b")
    mgr.save(a)
    mgr.save(b)
    mgr2 = BrowserTaskManager(storage_dir=tmp_path)
    tasks = mgr2.load_all()
    assert len(tasks) == 2


def test_manager_find_by_state():
    mgr = BrowserTaskManager()
    t = mgr.create("g")
    t.transition(BrowserTaskState.RUNNING)
    assert mgr.find_by_state(BrowserTaskState.RUNNING) == [t]


def test_pause_and_cancel():
    t = BrowserTask(task_id="t1", goal="g")
    t.transition(BrowserTaskState.RUNNING)
    t.mark_paused("user took control")
    assert t.state == BrowserTaskState.PAUSED
    t.transition(BrowserTaskState.CANCELLED, reason="user cancelled")
    assert t.state == BrowserTaskState.CANCELLED
    assert t.cancel_reason == "user cancelled"


def test_secret_keys_exposed():
    from tools.browser.task_state import secret_keys
    assert "password" in secret_keys()
    assert "otp" in secret_keys()


def test_no_secrets_in_persisted_file(tmp_path):
    mgr = BrowserTaskManager(storage_dir=tmp_path)
    t = mgr.create("g")
    t.task_data = {"password": "hunter2", "note": "fine"}
    mgr.save(t)
    raw = (tmp_path / f"{t.task_id}.json").read_text()
    assert "hunter2" not in raw
    assert "fine" in raw
