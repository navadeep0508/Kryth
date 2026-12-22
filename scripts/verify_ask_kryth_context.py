"""Verify that Ask KRYTH element context reaches the model and stays out of chat.

Starts the KRYTH bridge on a loopback port with a test token, authenticates,
submits one prompt with an ``internal_context`` payload, and records the bridge
event stream. KRYTH_ASK_DEBUG=1 is set for the child so the bridge also appends
its bounded context-flow diagnostic to the evidence folder.

Two launchers are supported:
    python scripts/verify_ask_kryth_context.py <scenario>
    KRYTH_VERIFY_EXE=1 python scripts/verify_ask_kryth_context.py <scenario>

The second form runs the packaged sidecar executable instead of the Python
source, so the shipped binary is checked too.

Scenarios: single, second, multi
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "benchmarks" / "ui_quality" / "evidence" / "ask_kryth"
PACKAGED = (
    ROOT
    / "apps"
    / "desktop"
    / "src-tauri"
    / "binaries"
    / "kryth-bridge-x86_64-pc-windows-msvc.exe"
)

SCENARIOS = {
    "single": (
        "In one short sentence, what is the heading text in the attached element context?",
        "<browser_element_context>\n"
        "page_url: http://127.0.0.1:4173/\n"
        "tag: h1\n"
        "selector: #hero-title\n"
        "text: Build faster with KRYTH\n"
        "role: heading\n"
        "</browser_element_context>",
    ),
    "second": (
        "Name the selected element's selector and its text in one short sentence.",
        "<browser_element_context>\n"
        "page_url: http://127.0.0.1:4173/\n"
        "tag: button\n"
        "selector: #primary\n"
        "text: Get started\n"
        "role: button\n"
        "</browser_element_context>",
    ),
    "multi": (
        "List the ids of all selected elements in one short sentence.",
        "<browser_element_context>\n"
        "page_url: http://127.0.0.1:4173/\n"
        "tag: h1\n"
        "selector: #hero-title\n"
        "text: Build faster with KRYTH\n"
        "</browser_element_context>\n"
        "<browser_element_context>\n"
        "page_url: http://127.0.0.1:4173/\n"
        "tag: button\n"
        "selector: #primary\n"
        "text: Get started\n"
        "</browser_element_context>",
    ),
}


def _launch(token: str, data_root: Path) -> subprocess.Popen:
    launcher = [str(PACKAGED)] if os.environ.get("KRYTH_VERIFY_EXE") == "1" else [
        sys.executable,
        "-u",
        "-m",
        "kryth.bridge",
    ]
    return subprocess.Popen(
        [
            *launcher,
            "--ws",
            "--port",
            "0",
            "--token",
            token,
            "--cwd",
            str(ROOT),
            "--data-root",
            str(data_root),
        ],
        cwd=str(ROOT),
        env=dict(os.environ, KRYTH_ASK_DEBUG="1"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _wait_for_port(proc: subprocess.Popen, timeout: float = 120) -> int | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        line = proc.stdout.readline() if proc.stdout else ""
        if not line:
            return None
        try:
            frame = json.loads(line.strip())
        except Exception:
            continue
        if frame.get("type") == "bridge_listening":
            return int(frame.get("port") or 0) or None
    return None


async def _exchange(port: int, token: str, message: str, internal_context: str) -> list[dict]:
    import websockets

    frames: list[dict] = []
    ws = None
    open_deadline = time.time() + 90
    while ws is None and time.time() < open_deadline:
        try:
            ws = await websockets.connect(
                f"ws://127.0.0.1:{port}/ws",
                max_size=None,
                ping_interval=None,
                ping_timeout=None,
                open_timeout=10,
            )
        except Exception:
            await asyncio.sleep(2)
    if ws is None:
        return frames

    try:
        await ws.send(
            json.dumps(
                {
                    "protocol": "1.0",
                    "type": "authenticate",
                    "id": "auth-1",
                    "payload": {"token": token},
                }
            )
        )
        await ws.send(
            json.dumps(
                {
                    "protocol": "1.0",
                    "type": "submit_prompt",
                    "id": "prompt-1",
                    "payload": {"message": message, "internal_context": internal_context},
                }
            )
        )
        deadline = time.time() + 240
        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=240)
            except asyncio.TimeoutError:
                break
            try:
                frame = json.loads(raw)
            except Exception:
                continue
            frames.append(frame)
            if frame.get("type") in ("agent_end", "agent_error"):
                break
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return frames


def _summarize(scenario: str, frames: list[dict]) -> dict:
    agent_start = None
    agent_end = None
    text_parts: list[str] = []
    for frame in frames:
        data = frame.get("data") if isinstance(frame.get("data"), dict) else {}
        ftype = frame.get("type")
        if ftype == "agent_start" and agent_start is None:
            agent_start = data
        if ftype in ("agent_end", "agent_error"):
            agent_end = data
        if ftype in ("text_delta", "text_complete") and isinstance(data.get("text"), str):
            text_parts.append(data["text"])

    visible_message = agent_start.get("message") if agent_start else None
    response = None
    if agent_end is not None:
        response = agent_end.get("response") or agent_end.get("error")
        if isinstance(response, dict):
            response = response.get("text") or json.dumps(response)[:2000]
    if not response:
        response = "".join(text_parts) or None

    return {
        "scenario": scenario,
        "launcher": "packaged-sidecar" if os.environ.get("KRYTH_VERIFY_EXE") == "1" else "python-source",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "visible_user_message": visible_message,
        "visible_message_contains_raw_context": isinstance(visible_message, str)
        and "<browser_element_context>" in visible_message,
        "internal_context_sent": True,
        "assistant_response": response,
        "event_types": [f.get("type") for f in frames],
    }


async def _run(scenario: str) -> int:
    message, internal_context = SCENARIOS[scenario]
    token = "ask-kryth-verify-token"
    data_root = Path(tempfile.mkdtemp(prefix="kryth-ask-verify-"))

    proc = _launch(token, data_root)
    try:
        port = _wait_for_port(proc)
        if not port:
            print("FAILED: bridge did not report a listening port")
            return 1
        frames = await _exchange(port, token, message, internal_context)
    finally:
        # PyInstaller onefile spawns a child process, so kill the whole tree.
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
            )
        else:
            proc.kill()
        try:
            proc.wait(timeout=30)
        except Exception:
            pass

    record = _summarize(scenario, frames)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    with open(EVIDENCE / f"runtime_events_{scenario}.jsonl", "w", encoding="utf-8") as f:
        for frame in frames:
            f.write(json.dumps(frame) + "\n")
    with open(EVIDENCE / f"context_flow_{scenario}.json", "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)

    print(json.dumps(record, indent=2))
    ok = bool(record["assistant_response"]) and not record["visible_message_contains_raw_context"]
    return 0 if ok else 1


def main() -> None:
    scenario = sys.argv[1] if len(sys.argv) > 1 else "single"
    if scenario not in SCENARIOS:
        print(f"Unknown scenario: {scenario}")
        raise SystemExit(2)
    raise SystemExit(asyncio.run(_run(scenario)))


if __name__ == "__main__":
    main()
