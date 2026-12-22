"""Listen to all bridge events during a browser navigation to see the complete flow."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DISCOVERY_PATH = Path("C:/Users/navadeep/AppData/Local/kryth/kryth/desktop/bridge.discovery.json")


async def main():
    import websockets

    bridge_info = json.loads(DISCOVERY_PATH.read_text(encoding="utf-8"))
    port = bridge_info["port"]
    token = bridge_info["serviceToken"]

    uri = f"ws://127.0.0.1:{port}/ws"
    async with websockets.connect(uri, additional_headers={"x-kryth-service-token": token}) as ws:
        print(f"[CONNECTED] port {port}")

        # Initialize
        init_cmd = {"protocol": "1.0", "type": "initialize", "id": "init-1", "payload": {"protocol_version": "1.0"}}
        await ws.send(json.dumps(init_cmd))
        resp = await asyncio.wait_for(ws.recv(), timeout=10)
        print(f"[INIT] {json.loads(resp).get('ok')}")

        # Submit prompt
        prompt_cmd = {
            "protocol": "1.0", "type": "submit_prompt", "id": "prompt-1",
            "payload": {"message": "Navigate to file:///C:/Users/navadeep/Documents/projects/kryth/benchmarks/ui_quality/baseline/saas_landing.html and take a snapshot. Report the page title and what you see."}
        }
        await ws.send(json.dumps(prompt_cmd))
        resp2 = await asyncio.wait_for(ws.recv(), timeout=10)
        print(f"[SUBMIT] {json.loads(resp2).get('ok')}")

        # Listen for ALL events
        print("\n[ALL EVENTS]")
        deadline = asyncio.get_event_loop().time() + 60.0
        while asyncio.get_event_loop().time() < deadline:
            remaining = deadline - asyncio.get_event_loop().time()
            try:
                event_raw = await asyncio.wait_for(ws.recv(), timeout=min(3, remaining))
            except asyncio.TimeoutError:
                print("  (timeout - no more events)")
                break
            evt = json.loads(event_raw)
            etype = evt.get("type", "?")
            seq = evt.get("seq", "?")
            data = evt.get("data", {})

            # Filter for important events
            if etype in ("browser_action_request", "browser_action_response", "tool_call_start", "tool_call_complete",
                         "tool_result", "agent_end", "text_complete", "command_result", "error"):
                print(f"  [{etype}] seq={seq}")
                if etype == "browser_action_request":
                    print(f"    action={data.get('action')} params={data.get('params')}")
                if etype == "tool_call_complete":
                    print(f"    tool={data.get('tool_name')} result={str(data.get('result', {}))[:300]}")
                if etype == "text_complete":
                    print(f"    content={str(data.get('content', ''))[:300]}")
                if etype == "agent_end":
                    print("    -> Agent turn ended")
                    break
                if etype == "error":
                    print(f"    error={data}")


if __name__ == "__main__":
    asyncio.run(main())
