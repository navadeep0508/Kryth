"""Phase 2.7 — Real browser navigation via submit_prompt through the bridge.

Fixed version with correct response parsing and longer listening window.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DISCOVERY_PATH = Path("C:/Users/navadeep/AppData/Local/kryth/kryth/desktop/bridge.discovery.json")


def load_bridge_info() -> dict[str, Any]:
    return json.loads(DISCOVERY_PATH.read_text(encoding="utf-8"))


def get_ok(data: dict[str, Any]) -> Any:
    """Extract ok from response data (nested inside data.data.ok)."""
    inner = data.get("data", {})
    if isinstance(inner, dict):
        return inner.get("ok")
    return None


async def submit_prompt_and_listen(port: int, token: str, message: str, timeout_s: float = 120.0) -> dict[str, Any]:
    import websockets

    uri = f"ws://127.0.0.1:{port}/ws"
    events: list[dict[str, Any]] = []
    browser_actions: list[dict[str, Any]] = []
    final_response = ""
    tool_call_complete = None

    async with websockets.connect(uri, additional_headers={"x-kryth-service-token": token}) as ws:
        print(f"[CONNECTED] WebSocket bridge on port {port}")

        # 1. Initialize
        init_cmd = {"protocol": "1.0", "type": "initialize", "id": "init-1", "payload": {"protocol_version": "1.0"}}
        await ws.send(json.dumps(init_cmd))
        resp = await asyncio.wait_for(ws.recv(), timeout=10)
        data = json.loads(resp)
        print(f"[INITIALIZE] ok={get_ok(data)}")

        # 2. Submit prompt
        prompt_cmd = {
            "protocol": "1.0",
            "type": "submit_prompt",
            "id": "prompt-1",
            "payload": {"message": message},
        }
        await ws.send(json.dumps(prompt_cmd))
        resp2 = await asyncio.wait_for(ws.recv(), timeout=10)
        data2 = json.loads(resp2)
        print(f"[SUBMIT_PROMPT] ok={get_ok(data2)}")

        # 3. Listen for events
        print(f"[LISTENING] for events ({timeout_s}s)...")
        deadline = asyncio.get_event_loop().time() + timeout_s
        last_event_time = asyncio.get_event_loop().time()

        while asyncio.get_event_loop().time() < deadline:
            remaining = deadline - asyncio.get_event_loop().time()
            gap = asyncio.get_event_loop().time() - last_event_time
            if gap > 25.0:
                print(f"  (no events for {gap:.0f}s - stopping)")
                break
            try:
                event_raw = await asyncio.wait_for(ws.recv(), timeout=min(3, remaining))
            except asyncio.TimeoutError:
                continue
            last_event_time = asyncio.get_event_loop().time()
            evt = json.loads(event_raw)
            events.append(evt)
            etype = evt.get("type", "?")

            if etype in ("browser_action_request", "tool_call_start", "tool_call_complete", "agent_end",
                         "text_complete", "command_result", "error"):
                print(f"  [EVENT] {etype} seq={evt.get('seq')}")
                if etype == "browser_action_request":
                    ba = evt.get("data", {})
                    browser_actions.append(ba)
                    print(f"    action={ba.get('action')} params={ba.get('params')}")
                if etype == "tool_call_complete":
                    td = evt.get("data", {})
                    tool_call_complete = td
                    result = td.get("result", {})
                    print(f"    tool={td.get('tool_name')} ok={result.get('ok')} error={result.get('error')}")
                    if result.get("ok") and result.get("text"):
                        print(f"    result text: {str(result['text'])[:500]}")
                if etype == "text_complete":
                    tc = evt.get("data", {})
                    final_response = tc.get("content", "")
                    print(f"    text: {final_response[:300]}")
                if etype == "agent_end":
                    print("    -> Agent turn ended")
                    break
                if etype == "error":
                    print(f"    error={evt.get('data')}")

    return {
        "events": events,
        "browser_actions": browser_actions,
        "final_response": final_response,
        "tool_call_complete": tool_call_complete,
        "event_count": len(events),
    }


async def main():
    print("=== KRYTH Phase 2.7 — Real Browser Navigation via submit_prompt ===\n")

    bridge_info = load_bridge_info()
    port = bridge_info["port"]
    token = bridge_info["serviceToken"]
    print(f"Bridge: port={port}")

    # Read the generated HTML
    html_path = Path("C:/Users/navadeep/Documents/projects/kryth/benchmarks/ui_quality/baseline/saas_landing.html")
    html_content = html_path.read_text(encoding="utf-8")
    print(f"Generated HTML: {len(html_content)} bytes")

    file_url = f"file:///{html_path}".replace("\\", "/")
    print(f"File URL: {file_url}\n")

    message = (
        f"Use the browser tool to navigate to {file_url}. Then take a snapshot of the page. "
        f"Report the page title, headings, and what you see on the page."
    )

    result = await submit_prompt_and_listen(port, token, message, timeout_s=120.0)

    print(f"\n=== RESULTS ===")
    print(f"Total events: {result['event_count']}")
    print(f"Browser actions dispatched: {len(result['browser_actions'])}")
    for ba in result["browser_actions"]:
        print(f"  - {ba.get('action')}: {ba.get('params')}")

    tc = result["tool_call_complete"]
    if tc:
        print(f"\nTool call complete: tool={tc.get('tool_name')}")
        result_data = tc.get("result", {})
        print(f"  ok={result_data.get('ok')}")
        if result_data.get("text"):
            print(f"  text: {str(result_data['text'])[:800]}")

    if result["final_response"]:
        print(f"\nAgent response:\n{result['final_response'][:1000]}")

    # Save results
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "bridge_port": port,
        "file_url": file_url,
        "html_bytes": len(html_content),
        "event_count": result["event_count"],
        "browser_actions": result["browser_actions"],
        "tool_call_complete": result["tool_call_complete"],
        "final_response": result["final_response"],
        "browser_navigation_verified": len(result["browser_actions"]) > 0,
        "navigation_completed": tc is not None and tc.get("result", {}).get("ok") is True,
    }
    out_path = Path("C:/Users/navadeep/Documents/projects/kryth/benchmarks/ui_quality/baseline/browser_navigation.json")
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nResults saved to {out_path}")
    print(f"Real browser navigation verified: {out['browser_navigation_verified']}")
    print(f"Navigation completed successfully: {out['navigation_completed']}")


if __name__ == "__main__":
    asyncio.run(main())
