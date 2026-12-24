"""Phase 4 P1 WebSocket Cancellation & Approval Regression (W01-W10)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import BridgeSession, _AsyncWSClient

OUT_FILE = Path(__file__).resolve().parents[2] / "artifacts" / "phase-4" / "traces" / "ws_regression.json"


async def _wait_for_event(sess: BridgeSession, etype: str, timeout: float = 20.0) -> dict | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            ev = await asyncio.wait_for(sess._event_queue.get(), timeout=max(0.1, deadline - time.monotonic()))
            if ev.get("type") == etype:
                return ev
        except asyncio.TimeoutError:
            break
    return None


async def main() -> None:
    base = Path(tempfile.mkdtemp(prefix="kryth-p4-ws-"))
    results: list[dict] = []
    cancel_ack_ms: list[float] = []
    cancel_to_end_ms: list[float] = []

    s1 = BridgeSession(base / "ws1", base / "dr1")
    await s1.start()
    try:
        # W01: Cancel active generation
        rid = uuid.uuid4().hex[:10]
        await s1.ws.send_text(json.dumps({"id": rid, "type": "submit_prompt", "payload": {"message": "Write a detailed 10-paragraph essay about distributed systems architecture."}}))
        await _wait_for_event(s1, "agent_start", timeout=10.0)
        await asyncio.sleep(0.5)
        t_c = time.perf_counter()
        ack = await s1.send_command("agent_cancel", {})
        ack_dt = round((time.perf_counter() - t_c) * 1000, 1)
        cancel_ack_ms.append(ack_dt)
        end_ev = await _wait_for_event(s1, "agent_end", timeout=15.0)
        end_dt = round((time.perf_counter() - t_c) * 1000, 1)
        cancel_to_end_ms.append(end_dt)
        w01_ok = bool(ack.get("data", {}).get("ok")) and end_ev is not None
        results.append({"test_id": "W01", "status": "PASS" if w01_ok else "FAIL", "ack_ms": ack_dt, "end_ms": end_dt})
        print(f"[W01] {'PASS' if w01_ok else 'FAIL'} ack={ack_dt}ms end={end_dt}ms", flush=True)

        # W02: Cancel during tool execution (sleep 20s)
        rid2 = uuid.uuid4().hex[:10]
        await s1.ws.send_text(json.dumps({"id": rid2, "type": "submit_prompt", "payload": {"message": "Run `python -c \"import time; time.sleep(20); print('SLEEP_DONE')\"` and report output."}}))
        tc_ev = await _wait_for_event(s1, "tool_call_start", timeout=20.0)
        await asyncio.sleep(0.8)
        t_c2 = time.perf_counter()
        ack2 = await s1.send_command("agent_cancel", {})
        ack2_dt = round((time.perf_counter() - t_c2) * 1000, 1)
        cancel_ack_ms.append(ack2_dt)
        end_ev2 = await _wait_for_event(s1, "agent_end", timeout=15.0)
        end2_dt = round((time.perf_counter() - t_c2) * 1000, 1)
        cancel_to_end_ms.append(end2_dt)
        w02_ok = tc_ev is not None and bool(ack2.get("data", {}).get("ok")) and end_ev2 is not None
        results.append({"test_id": "W02", "status": "PASS" if w02_ok else "FAIL", "ack_ms": ack2_dt, "end_ms": end2_dt})
        print(f"[W02] {'PASS' if w02_ok else 'FAIL'} ack={ack2_dt}ms end={end2_dt}ms", flush=True)

        # W10: Follow-up immediately after cancellation
        r_follow = await s1.run_prompt("W10", "What is 11 * 12? Reply with just the number.", new_session=False)
        w10_ok = "132" in r_follow["final_text"]
        results.append({"test_id": "W10", "status": "PASS" if w10_ok else "FAIL", "duration_ms": r_follow["duration_ms"]})
        print(f"[W10] {'PASS' if w10_ok else 'FAIL'} ({r_follow['duration_ms']}ms)", flush=True)

        # W03: get_state / non-blocking command while active turn is running
        rid3 = uuid.uuid4().hex[:10]
        await s1.ws.send_text(json.dumps({"id": rid3, "type": "submit_prompt", "payload": {"message": "Explain TCP in 4 sentences."}}))
        await _wait_for_event(s1, "agent_start", timeout=10.0)
        t_st = time.perf_counter()
        st_res = await s1.send_command("get_state", {}, timeout=5.0)
        st_dt = round((time.perf_counter() - t_st) * 1000, 1)
        await _wait_for_event(s1, "agent_end", timeout=30.0)
        w03_ok = st_res.get("type") == "state_snapshot"
        results.append({"test_id": "W03", "status": "PASS" if w03_ok else "FAIL", "get_state_while_active_ms": st_dt})
        print(f"[W03] {'PASS' if w03_ok else 'FAIL'} get_state={st_dt}ms", flush=True)

        # W04 & W05: submit_user_input mismatched/unknown request_id rejected safely
        bad_ui = await s1.send_command("submit_user_input", {"request_id": "unknown-req-999", "value": "yes"})
        w05_ok = bad_ui.get("type") == "command_result" and bad_ui.get("data", {}).get("ok") is False
        results.append({"test_id": "W05", "status": "PASS" if w05_ok else "FAIL", "response": bad_ui.get("data")})
        print(f"[W05] {'PASS' if w05_ok else 'FAIL'}", flush=True)

        # W06: Repeated cancellation (3x) is idempotent and does not crash bridge
        acks = []
        for _ in range(3):
            res_c = await s1.send_command("agent_cancel", {})
            acks.append(res_c.get("data", {}).get("ok"))
        w06_ok = all(a is True for a in acks)
        results.append({"test_id": "W06", "status": "PASS" if w06_ok else "FAIL"})
        print(f"[W06] {'PASS' if w06_ok else 'FAIL'}", flush=True)

        # W07: WebSocket disconnect and reconnect
        snap = await s1.send_command("get_state", {})
        epoch = (snap.get("data") or {}).get("service_epoch")
        await s1.ws.close()
        s1._reader_task.cancel()
        s1.ws = _AsyncWSClient("127.0.0.1", s1.port)
        await s1.ws.connect()
        await s1.ws.send_text(json.dumps({"token": s1.token}))
        s1._reader_task = asyncio.create_task(s1._read_loop())
        rec = await s1.send_command("reconnect", {"last_seq": 0, "service_epoch": epoch})
        w07_ok = rec.get("data", {}).get("ok") is True
        results.append({"test_id": "W07", "status": "PASS" if w07_ok else "FAIL"})
        print(f"[W07] {'PASS' if w07_ok else 'FAIL'}", flush=True)

        # W08: Two independent sessions - cancel one, other unaffected
        s2 = BridgeSession(base / "ws2", base / "dr2")
        await s2.start()
        try:
            await s1.ws.send_text(json.dumps({"id": uuid.uuid4().hex[:10], "type": "submit_prompt", "payload": {"message": "Write a long poem."}}))
            await _wait_for_event(s1, "agent_start", timeout=10.0)
            await s1.send_command("agent_cancel", {})
            await _wait_for_event(s1, "agent_end", timeout=15.0)
            r_s2 = await s2.run_prompt("W08_s2", "What is 5 * 5? Reply with just the number.", new_session=False)
            w08_ok = "25" in r_s2["final_text"]
            results.append({"test_id": "W08", "status": "PASS" if w08_ok else "FAIL"})
            print(f"[W08] {'PASS' if w08_ok else 'FAIL'}", flush=True)
        finally:
            await s2.stop()

        # W09: Shutdown during active request cleans up child process
        await s1.ws.send_text(json.dumps({"id": uuid.uuid4().hex[:10], "type": "submit_prompt", "payload": {"message": "Count slowly to 100."}}))
        await asyncio.sleep(0.5)
        await s1.stop()
        w09_ok = s1.proc.poll() is not None
        results.append({"test_id": "W09", "status": "PASS" if w09_ok else "FAIL"})
        print(f"[W09] {'PASS' if w09_ok else 'FAIL'}", flush=True)
    finally:
        await s1.stop()
        shutil.rmtree(base, ignore_errors=True)

    summary = {
        "results": results,
        "passed": sum(1 for r in results if r["status"] == "PASS"),
        "total": len(results),
        "cancel_ack_median_ms": round(statistics.median(cancel_ack_ms), 1) if cancel_ack_ms else None,
        "cancel_to_end_median_ms": round(statistics.median(cancel_to_end_ms), 1) if cancel_to_end_ms else None,
    }
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("WS Regression Summary:", json.dumps({k: v for k, v in summary.items() if k != "results"}))


if __name__ == "__main__":
    asyncio.run(main())
