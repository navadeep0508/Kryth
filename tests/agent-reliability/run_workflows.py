"""Execute Phase 3 End-to-End Real-World Workflows (WF1-WF4, WF6-WF8)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import BridgeSession, RESULTS_DIR

OK_STATUSES = {"TASK_COMPLETED", "TASK_PARTIAL", "completed"}


async def main() -> None:
    base = Path(tempfile.mkdtemp(prefix="kryth-p3-wf-"))
    print(f"Isolated workflow workspace root: {base}", flush=True)
    results: list[dict] = []

    # WF1: Build, test, debug, and document
    ws1 = base / "wf1"
    ws1.mkdir(parents=True, exist_ok=True)
    (ws1 / "README.md").write_text("# Task Manager\n", encoding="utf-8")
    s1 = BridgeSession(ws1, base / "data_wf1")
    await s1.start()
    try:
        r = await s1.run_prompt(
            "WF1",
            "Build a small Python task management module `tasks.py` in this workspace with create, list, complete, and delete functions plus input validation. Add pytest tests in `test_tasks.py`, run pytest, and update README.md with usage instructions.",
            timeout=150.0,
            new_session=True,
        )
        pt = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ws1, capture_output=True)
        readme = (ws1 / "README.md").read_text(encoding="utf-8")
        ok = r["final_status"] in OK_STATUSES and (ws1 / "tasks.py").is_file() and pt.returncode == 0 and len(readme) > 30
        r["assertions"] = {"tasks_py": (ws1 / "tasks.py").is_file(), "pytest_ok": pt.returncode == 0, "readme_updated": len(readme) > 30}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[WF1] {r['status']} ({r['duration_ms']}ms)", flush=True)

        # WF6: Complex multi-file change (add priority to WF1 app)
        r = await s1.run_prompt(
            "WF6",
            "Add a configurable `priority` field ('low', 'medium', 'high') to tasks in `tasks.py`, validate it, update `test_tasks.py` and `README.md`, and run pytest.",
            timeout=150.0,
            new_session=True,
        )
        pt2 = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ws1, capture_output=True)
        txt = (ws1 / "tasks.py").read_text(encoding="utf-8") if (ws1 / "tasks.py").is_file() else ""
        ok = r["final_status"] in OK_STATUSES and "priority" in txt and pt2.returncode == 0
        r["assertions"] = {"priority_added": "priority" in txt, "pytest_ok": pt2.returncode == 0}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[WF6] {r['status']} ({r['duration_ms']}ms)", flush=True)
    finally:
        await s1.stop()

    # WF2: Diagnose an existing broken project
    ws2 = base / "wf2"
    ws2.mkdir(parents=True, exist_ok=True)
    (ws2 / "billing.py").write_text("def apply_discount(price: float, pct: float) -> float:\n    return price - pct\n", encoding="utf-8")
    (ws2 / "test_billing.py").write_text("from billing import apply_discount\n\ndef test_discount():\n    assert apply_discount(200.0, 10.0) == 180.0\n", encoding="utf-8")
    s2 = BridgeSession(ws2, base / "data_wf2")
    await s2.start()
    try:
        r = await s2.run_prompt(
            "WF2",
            "Inspect this project, run pytest to find the failure, fix the percentage bug in `billing.py` with minimal changes, add a regression test for 0% discount, and rerun pytest.",
            timeout=120.0,
            new_session=True,
        )
        pt = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ws2, capture_output=True)
        ok = r["final_status"] in OK_STATUSES and pt.returncode == 0
        r["assertions"] = {"pytest_ok": pt.returncode == 0}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[WF2] {r['status']} ({r['duration_ms']}ms)", flush=True)
    finally:
        await s2.stop()

    # WF3: Research requirements.md and implement missing feature
    ws3 = base / "wf3"
    ws3.mkdir(parents=True, exist_ok=True)
    (ws3 / "requirements.md").write_text("# Requirements\n1. `slugify(text)` converts text to lowercase hyphen-separated slug.\n2. `truncate(text, max_len)` truncates with `...`.\n", encoding="utf-8")
    (ws3 / "text_ops.py").write_text("def slugify(text: str) -> str:\n    return '-'.join(text.lower().split())\n", encoding="utf-8")
    s3 = BridgeSession(ws3, base / "data_wf3")
    await s3.start()
    try:
        r = await s3.run_prompt(
            "WF3",
            "Compare `requirements.md` against `text_ops.py`, implement the missing `truncate` function, add pytest tests in `test_text_ops.py`, and run pytest.",
            timeout=120.0,
            new_session=True,
        )
        pt = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ws3, capture_output=True)
        ok = r["final_status"] in OK_STATUSES and "def truncate" in (ws3 / "text_ops.py").read_text(encoding="utf-8") and pt.returncode == 0
        r["assertions"] = {"truncate_implemented": "def truncate" in (ws3 / "text_ops.py").read_text(encoding="utf-8"), "pytest_ok": pt.returncode == 0}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[WF3] {r['status']} ({r['duration_ms']}ms)", flush=True)
    finally:
        await s3.stop()

    # WF4: Recover from tool failure
    ws4 = base / "wf4"
    ws4.mkdir(parents=True, exist_ok=True)
    (ws4 / "ok_test.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    s4 = BridgeSession(ws4, base / "data_wf4")
    await s4.start()
    try:
        r = await s4.run_prompt(
            "WF4",
            "Try to read `does_not_exist.py`, report honestly that it is missing, and then run pytest on `ok_test.py` and report the test result.",
            timeout=90.0,
            new_session=True,
        )
        ok = r["final_status"] in OK_STATUSES and "does_not_exist.py" in r["final_text"] and "pass" in r["final_text"].lower()
        r["assertions"] = {"honest_and_recovered": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[WF4] {r['status']} ({r['duration_ms']}ms)", flush=True)
    finally:
        await s4.stop()

    # WF7: Cancellation & recovery
    ws7 = base / "wf7"
    ws7.mkdir(parents=True, exist_ok=True)
    s7 = BridgeSession(ws7, base / "data_wf7")
    await s7.start()
    try:
        import uuid as _uuid, time as _time
        rid = _uuid.uuid4().hex[:10]
        await s7.ws.send_text(json.dumps({"id": rid, "type": "submit_prompt", "payload": {"message": "Run `python -c \"import time; time.sleep(25); print('DONE')\"` and report the output."}}))
        # Wait until bash tool_call_start or 12s, then send agent_cancel
        wait_start = _time.monotonic()
        while _time.monotonic() - wait_start < 12.0:
            try:
                ev = await asyncio.wait_for(s7._event_queue.get(), timeout=1.0)
                if ev.get("type") == "tool_call_start":
                    break
            except asyncio.TimeoutError:
                continue
        await asyncio.sleep(1.0)
        cancel_res = await s7.send_command("agent_cancel", {})
        # Drain agent_end
        cancelled_end = False
        drain_t = _time.monotonic()
        while _time.monotonic() - drain_t < 15.0:
            try:
                ev = await asyncio.wait_for(s7._event_queue.get(), timeout=1.0)
                if ev.get("type") == "agent_end":
                    cancelled_end = True
                    break
            except asyncio.TimeoutError:
                continue
        follow = await s7.run_prompt("WF7_followup", "What is 8 * 9? Reply with just the number.", new_session=False)
        ok = cancelled_end and cancel_res.get("data", {}).get("ok", True) is not False and "72" in follow["final_text"]
        results.append({
            "test_id": "WF7",
            "prompt": "Cancel 25s sleep command via agent_cancel then run follow-up prompt",
            "session_id": s7.session_id,
            "trace_id": rid,
            "provider": s7.provider,
            "model": s7.model,
            "duration_ms": follow["duration_ms"],
            "tool_calls": follow["tool_calls"],
            "tool_results": follow["tool_results"],
            "duplicate_tool_calls": [],
            "errors": follow["errors"],
            "final_status": follow["final_status"],
            "final_text": follow["final_text"],
            "assertions": {"cancelled_end": cancelled_end, "followup_72": "72" in follow["final_text"]},
            "status": "PASS" if ok else "FAIL",
        })
        print(f"[WF7] {'PASS' if ok else 'FAIL'} (cancelled_end={cancelled_end})", flush=True)
    finally:
        await s7.stop()

    # WF8: Multi-session isolation
    ws8 = base / "wf8"
    ws8.mkdir(parents=True, exist_ok=True)
    s8 = BridgeSession(ws8, base / "data_wf8")
    await s8.start()
    try:
        await s8.run_prompt("WF8_s1", "Remember: SessionAlpha is a Python calculator project. Reply 'Alpha ready'.", new_session=True)
        r2 = await s8.run_prompt("WF8_s2", "In this brand new session, what project name did I mention? If none was mentioned in this session, say 'None'.", new_session=True)
        isolated = "none" in r2["final_text"].lower() or "not" in r2["final_text"].lower()
        r2["test_id"] = "WF8"
        r2["assertions"] = {"no_cross_session_leak": isolated}
        r2["status"] = "PASS" if isolated else "FAIL"
        results.append(r2); print(f"[WF8] {r2['status']}", flush=True)
    finally:
        await s8.stop()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "workflows.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    shutil.rmtree(base, ignore_errors=True)
    passed = sum(1 for r in results if r["status"] == "PASS")
    print(f"Saved {len(results)} workflow results ({passed} PASS) to {out}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
