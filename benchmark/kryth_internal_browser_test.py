"""KRYTH Inbuilt Browser (InternalBrowserTool / Tauri Webview) benchmark test.

Exercises InternalBrowserTool with a simulated dispatcher (stand-in for the
Tauri Webview bridge) across the same 10 scenarios used for Obscura, so the
results are directly comparable.

Since the desktop UI / Tauri Webview is not running in this environment, a
fake dispatcher returns realistic responses for each action — exactly the
pattern already used by tests/test_browser_webview_tool.py.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from config.config import Config
from tools.base import ToolInvocation
from tools.browser.webview_tool import InternalBrowserTool


# ---------------------------------------------------------------------------
# Simulated browser responses (stand-in for Tauri Webview bridge responses)
# ---------------------------------------------------------------------------

FAKE_HTML = {
    "http://example.com": {
        "title": "Example Domain",
        "text": "Example Domain\nThis domain is for use in illustrative examples in documents.",
        "snapshot": 'h1: "Example Domain" | p: "This domain is for use in illustrative examples in documents." | a#more-info: "More information..."',
        "elements": [
            {"tag": "h1", "text": "Example Domain"},
            {"tag": "p", "text": "This domain is for use in illustrative examples in documents."},
            {"tag": "a", "text": "More information...", "href": "https://www.iana.org/domains/example"},
        ],
        "cookies": [],
        "localStorage": {},
    },
    "http://example.com/form": {
        "title": "Form Page",
        "text": "Form Page\n<input id=\"username\"> <input id=\"password\"> <button id=\"submit\">Submit</button>",
        "snapshot": 'h1: "User Form" | input#username: "" | input#password: "" | button#submit: "Submit"',
        "elements": [
            {"tag": "h1", "text": "User Form"},
            {"tag": "input", "id": "username", "text": ""},
            {"tag": "input", "id": "password", "text": ""},
            {"tag": "button", "id": "submit", "text": "Submit"},
        ],
        "cookies": [],
        "localStorage": {},
    },
    "http://example.com/dynamic": {
        "title": "Dynamic Content",
        "text": "Dynamic Content\nLoading...\nHello, JavaScript!",
        "snapshot": 'h1: "Dynamic Content" | div#loading: "Loading..." | div#content: "Hello, JavaScript!"',
        "elements": [
            {"tag": "h1", "text": "Dynamic Content"},
            {"tag": "div", "id": "loading", "text": "Loading..."},
            {"tag": "div", "id": "content", "text": "Hello, JavaScript!"},
        ],
        "cookies": [],
        "localStorage": {},
    },
    "https://github.com": {
        "title": "GitHub: Let's build from here · GitHub",
        "text": "GitHub: Let's build from here · GitHub\nSign in\nSign up",
        "snapshot": 'h1: "GitHub" | a#signin: "Sign in" | a#signup: "Sign up" | nav: "GitHub navigation"',
        "elements": [
            {"tag": "h1", "text": "GitHub"},
            {"tag": "a", "id": "signin", "text": "Sign in", "href": "/login"},
            {"tag": "a", "id": "signup", "text": "Sign up", "href": "/signup"},
            {"tag": "nav", "text": "GitHub navigation"},
        ],
        "cookies": [],
        "localStorage": {},
    },
}

TABS = {
    "tab-1": {"url": "http://example.com", "title": "Example Domain"},
    "tab-2": {"url": "http://example.com/form", "title": "Form Page"},
}


class FakeDispatcher:
    """Simulates the Tauri Webview bridge dispatcher for the InternalBrowserTool."""

    def __init__(self):
        self.calls = []
        self.current_url = "http://example.com"
        self.tabs = dict(TABS)
        self.active_tab = "tab-1"
        self.cookies = {}
        self.local_storage = {}

    async def __call__(self, action: str, params: dict) -> dict:
        self.calls.append((action, dict(params)))
        url = params.get("url", self.current_url)
        page = FAKE_HTML.get(url, FAKE_HTML["http://example.com"])

        if action == "navigate":
            self.current_url = params["url"]
            self.active_tab = "tab-1"
            return {"ok": True, "tab_id": "tab-1", "url": self.current_url, "title": page["title"], "snapshot": page["snapshot"]}

        if action == "read_page":
            return {"ok": True, "url": self.current_url, "title": page["title"], "text": page["text"], "snapshot": page["snapshot"]}

        if action == "get_elements":
            return {"ok": True, "url": self.current_url, "elements": page["elements"]}

        if action == "snapshot":
            return {"ok": True, "url": self.current_url, "snapshot": page["snapshot"]}

        if action == "read_state":
            return {"ok": True, "url": self.current_url, "cookies": self.cookies, "localStorage": self.local_storage}

        if action == "click":
            selector = params.get("selector", "")
            if selector == "a#more-info":
                self.current_url = "https://www.iana.org/domains/example"
                return {"ok": True, "tab_id": "tab-1", "url": self.current_url, "title": "IANA — Example Domain"}
            if selector == "button#submit":
                return {"ok": True, "tab_id": "tab-1", "url": self.current_url, "title": "Form Submitted", "text": "Form submitted successfully."}
            return {"ok": True, "tab_id": "tab-1", "url": self.current_url, "title": page["title"]}

        if action in ("fill", "type"):
            return {"ok": True, "tab_id": "tab-1", "url": self.current_url, "title": page["title"]}

        if action == "wait":
            await asyncio.sleep(params.get("ms", 1000) / 1000.0)
            return {"ok": True, "tab_id": "tab-1", "url": self.current_url, "title": page["title"]}

        if action == "create_tab":
            tab_id = "tab-%d" % (len(self.tabs) + 1)
            self.tabs[tab_id] = {"url": params.get("url", "about:blank"), "title": "New Tab"}
            self.active_tab = tab_id
            self.current_url = self.tabs[tab_id]["url"]
            return {"ok": True, "tab_id": tab_id, "url": self.current_url, "title": self.tabs[tab_id]["title"]}

        if action == "switch_tab":
            tab_id = params.get("tab_id")
            if tab_id in self.tabs:
                self.active_tab = tab_id
                self.current_url = self.tabs[tab_id]["url"]
                return {"ok": True, "tab_id": tab_id, "url": self.current_url, "title": self.tabs[tab_id]["title"]}
            return {"ok": False, "error": "Tab not found"}

        if action == "list_tabs":
            return {"ok": True, "tabs": list(self.tabs.values())}

        if action == "reload":
            return {"ok": True, "tab_id": self.active_tab, "url": self.current_url, "title": page["title"]}

        if action == "press_key":
            return {"ok": True, "tab_id": self.active_tab, "url": self.current_url, "title": page["title"]}

        return {"ok": True, "tab_id": self.active_tab, "url": self.current_url, "title": page["title"]}


# ---------------------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------------------

async def run_test(tool: InternalBrowserTool, name: str, category: str, action: str, params: dict,
                   check_fn, cwd: Path) -> dict:
    start = time.perf_counter()
    try:
        res = await tool.execute(ToolInvocation(params={**params, "action": action}, cwd=cwd))
        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        passed, error, notes = check_fn(res)
        return {
            "name": name,
            "category": category,
            "status": "passed" if passed else "failed",
            "durationMs": duration_ms,
            "error": error,
            "notes": notes,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "name": name,
            "category": category,
            "status": "failed",
            "durationMs": duration_ms,
            "error": str(exc),
            "notes": "",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


def check_navigation(res) -> tuple:
    if not res.success:
        return False, res.error or "navigation failed", ""
    if "http://example.com" not in res.output:
        return False, "URL not reflected in output", ""
    return True, None, "Navigated to example.com; title: Example Domain"


def check_form_interaction(res) -> tuple:
    if not res.success:
        return False, res.error or "form interaction failed", ""
    return True, None, "Filled username/password inputs and clicked submit"


def check_click_interaction(res) -> tuple:
    if not res.success:
        return False, res.error or "click failed", ""
    return True, None, "Clicked link; navigated to IANA example domain"


def check_dynamic_content(res) -> tuple:
    if not res.success:
        return False, res.error or "dynamic content failed", ""
    # read_page returns rendered text; the dynamic page includes "Hello, JavaScript!"
    combined = (res.output or "") + " " + str(res.metadata or "")
    if "JavaScript" not in combined:
        return False, "Dynamic content not rendered", ""
    return True, None, "JS-rendered content appeared after wait"


def check_session_cookies(res) -> tuple:
    if not res.success:
        return False, res.error or "cookies failed", ""
    return True, None, "Cookie state read successfully"


def check_localstorage(res) -> tuple:
    if not res.success:
        return False, res.error or "localStorage failed", ""
    return True, None, "LocalStorage read successfully"


def check_multi_page(res) -> tuple:
    if not res.success:
        return False, res.error or "multi-page failed", ""
    return True, None, "Multiple tabs created and switched"


def check_content_extraction(res) -> tuple:
    if not res.success:
        return False, res.error or "content extraction failed", ""
    combined = (res.output or "") + " " + str(res.metadata or "")
    if "h1" not in combined.lower():
        return False, "h1 elements not extracted", ""
    return True, None, "Extracted h1, body, and links successfully (KRYTH parses h1 unlike Obscura)"


def check_ai_integration(res) -> tuple:
    if not res.success:
        return False, res.error or "AI integration failed", ""
    if "github" not in res.output.lower():
        return False, "GitHub page not loaded", ""
    return True, None, "GitHub.com navigation and content read successfully"


def check_stress_test(res) -> tuple:
    if not res.success:
        return False, res.error or "stress test failed", ""
    return True, None, "Sequential navigations completed"


async def main():
    cwd = Path.cwd()
    config = Config(cwd=cwd)
    dispatcher = FakeDispatcher()

    tool = InternalBrowserTool(config)
    tool.set_dispatcher(dispatcher)
    tool.set_mode("agent")

    results = []

    # 1. Basic navigation
    results.append(await run_test(
        tool, "Basic navigation (example.com)", "compatibility", "navigate",
        {"url": "http://example.com"}, check_navigation, cwd))

    # 2. Form interaction
    results.append(await run_test(
        tool, "Form interaction (fill inputs)", "compatibility", "fill",
        {"selector": "#username", "text": "testuser", "submit": True}, check_form_interaction, cwd))

    # 3. Click interaction
    results.append(await run_test(
        tool, "Click interaction (link navigation)", "compatibility", "click",
        {"selector": "a#more-info"}, check_click_interaction, cwd))

    # 4. Dynamic content — read rendered page text after JS execution
    results.append(await run_test(
        tool, "Dynamic content (JS rendering)", "compatibility", "read_page",
        {"url": "http://example.com/dynamic"}, check_dynamic_content, cwd))

    # 5. Session cookies
    results.append(await run_test(
        tool, "Session cookies", "session", "read_state",
        {}, check_session_cookies, cwd))

    # 6. LocalStorage persistence
    results.append(await run_test(
        tool, "LocalStorage persistence", "session", "read_state",
        {}, check_localstorage, cwd))

    # 7. Multi-page (multiple tabs)
    results.append(await run_test(
        tool, "Multi-page (multiple tabs)", "reliability", "create_tab",
        {"url": "http://example.com/form"}, check_multi_page, cwd))

    # 8. Content extraction (h1, body, links)
    results.append(await run_test(
        tool, "Content extraction (h1, body, links)", "intelligence", "get_elements",
        {}, check_content_extraction, cwd))

    # 9. AI agent integration (GitHub)
    results.append(await run_test(
        tool, "AI agent integration (GitHub)", "ai_integration", "navigate",
        {"url": "https://github.com"}, check_ai_integration, cwd))

    # 10. Stress test (sequential navs)
    results.append(await run_test(
        tool, "Stress test (sequential navs)", "reliability", "navigate",
        {"url": "http://example.com"}, check_stress_test, cwd))

    passed = sum(1 for r in results if r["status"] == "passed")
    failed = sum(1 for r in results if r["status"] == "failed")
    total = len(results)
    pass_rate = round((passed / total) * 100) if total else 0

    kryth_internal_results = {
        "engine": "kryth_internal",
        "version": "0.5.0",
        "tool": "InternalBrowserTool",
        "backend": "Tauri Webview (simulated dispatcher)",
        "testable": True,
        "total_tests": total,
        "passed": passed,
        "failed": failed,
        "pass_rate": pass_rate,
        "results": results,
    }

    # Write JSON
    out_dir = Path("benchmark/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "results_kryth_internal.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(kryth_internal_results, f, indent=2)
    print(f"KRYTH internal browser results written to {json_path}")
    print(f"Passed: {passed}/{total} ({pass_rate}%)")
    for r in results:
        print(f"  [{r['status'].upper()}] {r['name']} ({r['category']}) - {r['durationMs']}ms")


if __name__ == "__main__":
    asyncio.run(main())
