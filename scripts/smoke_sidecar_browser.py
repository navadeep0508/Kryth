"""Smoke-test the packaged bridge binary over its real WebSocket.

Proves the rebuilt sidecar starts, authenticates, and has the Phase 3.3
browser-task commands registered (not just present in the repo source).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe"
TOKEN = "live-smoke-token-123"
PORT = 8791


async def main() -> int:
    import websockets
    from websockets.asyncio.client import connect

    proc = subprocess.Popen(
        [str(EXE), "--port", str(PORT), "--token", TOKEN, "--data-root",
         str(Path(os.environ["TEMP"]) / "kryth-sidecar-smoke")],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "APPDATA": str(Path(os.environ["TEMP"]) / "kryth-sidecar-appdata")},
    )
    try:
        deadline = time.time() + 60
        ready = False
        while time.time() < deadline:
            line = proc.stdout.readline() if proc.stdout else ""
            if not line:
                if proc.poll() is not None:
                    break
                await asyncio.sleep(0.2)
                continue
            if "bridge_listening" in line:
                ready = True
                print("listening:", line.strip()[:160])
                break
        if not ready:
            print("FAIL: bridge never printed bridge_listening")
            return 1

        uri = f"ws://127.0.0.1:{PORT}"
        ws = await asyncio.wait_for(connect(uri, additional_headers={"x-kryth-service-token": TOKEN}), timeout=10)
        try:
            results: dict[str, dict] = {}

            async def wait_for(kind: str, timeout: float = 60.0) -> dict:
                end = time.time() + timeout
                while time.time() < end:
                    raw = await asyncio.wait_for(ws.recv(), timeout=end - time.time())
                    ev = json.loads(raw)
                    if ev.get("type") == kind:
                        return ev
                raise TimeoutError(kind)

            state = await wait_for("session_ready", timeout=120)
            print("session_ready ok, agent state:", (state.get("data") or {}).get("agent_state"))

            for cmd in ("cancel_browser_task", "pause_browser_task", "resume_browser_task"):
                await ws.send(json.dumps({"type": cmd, "payload": {"task_id": "bt-smoke"}}))
                ev = await wait_for("command_result")
                data = ev.get("data") or {}
                results[cmd] = data
                print(cmd, "->", json.dumps(data)[:180])

            # The new commands must exist: the error is about the task runtime,
            # never "Unknown command".
            for cmd, data in results.items():
                text = json.dumps(data)
                assert "unknown command" not in text.lower(), (cmd, data)
                assert data.get("command") == cmd, (cmd, data)
            print("PASS: packaged sidecar exposes Phase 3.3 browser task commands")
            return 0
        finally:
            await ws.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
