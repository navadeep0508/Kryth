"""Diagnostic: attempt to use the real KrythService._dispatch_browser_action
with InternalBrowserTool, to confirm the exact blocker when no Tauri frontend
or browser extension is available."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.config import Config
from kryth.bridge.service import KrythService
from tools.base import ToolInvocation
from tools.browser.webview_tool import InternalBrowserTool


async def main():
    config = Config(cwd=ROOT)
    print("Config created. browser.execution_target =", config.browser.execution_target)

    events = []

    async def stub_emit(event_type, data=None, *, request_id=None):
        events.append((event_type, data))
        print(f"  [emit] {event_type} request_id={request_id}")

    service = KrythService(config, emit=stub_emit)
    print("KrythService created. browser_target =", service._browser_target)

    tool = InternalBrowserTool(config)
    tool.set_dispatcher(service._dispatch_browser_action)
    tool.set_mode("agent")
    print("InternalBrowserTool configured with real dispatcher.")

    # Try one navigate action. This will emit browser_action_request, then
    # wait 15s for a browser_action_response that never comes (no Tauri
    # frontend / no extension).
    print("\nAttempting browser navigate (expect 15s timeout)...")
    try:
        res = await asyncio.wait_for(
            tool.execute(
                ToolInvocation(
                    params={"action": "navigate", "url": "http://example.com"},
                    cwd=str(ROOT),
                )
            ),
            timeout=20.0,
        )
        print("RESULT:", res)
    except asyncio.TimeoutError:
        print("TIMEOUT: the whole execute() call exceeded 20s (dispatcher waits 15s internally).")
    except Exception as exc:
        print(f"EXCEPTION: {type(exc).__name__}: {exc}")

    print("\nEmitted events:", [(e[0], None) for e in events])


if __name__ == "__main__":
    asyncio.run(main())
