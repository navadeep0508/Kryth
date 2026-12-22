from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tools.base import Tool


def get_tool_guidelines_section(tools: list["Tool"], *, lean: bool = False) -> str:
    """Generate tool usage guidelines.

    `lean=True` is for small-context models: it keeps the tool list and the
    two rules that matter most, and drops the long browser/MCP playbooks that
    weaker models drop instead of following.
    """

    regular_tools = [t for t in tools if not t.name.startswith("subagent_")]
    subagent_tools = [t for t in tools if t.name.startswith("subagent_")]

    guidelines = """# Tool Usage Guidelines

You have access to the following tools to accomplish your tasks:

"""

    for tool in regular_tools:
        description = tool.description
        if len(description) > 100:
            description = description[:100] + "..."
        guidelines += f"- **{tool.name}**: {description}\n"

    if lean:
        guidelines += """
## Rules

1. `read_file` before `edit_file`. `edit_file` needs the exact `old_string`.
2. Use `multi_write` for a small batch of new files, types/data first.
3. Never overwrite `package.json`, `tsconfig.json`, `next.config.*`, `globals.css` or `tailwind.config.*`; read them and use `edit_file`.
4. Run the project check (`npx tsc --noEmit`, `ruff check`, `cargo check`) after code changes.
5. Use `ask_user` for questions instead of plain text.
"""
        return guidelines


    if subagent_tools:
        guidelines += "\n## Sub-Agents\n\n"
        for tool in subagent_tools:
            description = tool.description
            if len(description) > 100:
                description = description[:100] + "..."
            guidelines += f"- **{tool.name}**: {description}\n"

    tool_names = {t.name for t in tools}
    has_external_browser = (not tools) or ("browser_setup" in tool_names) or ("browser_execute_plan" in tool_names)

    guidelines += """
## Best Practices

1. **File Operations**:
   - Use `read_file` before editing to understand current content
   - Use `edit` for surgical changes (search/replace)
   - Use `write_file` for creating new files or complete rewrites
   - Use `apply_patch` when a change spans 2 or more files, instead of several
     `edit` calls: it creates, updates, deletes and renames in one batch and
     writes nothing unless every operation applies cleanly

2. **Search and Discovery**:
   - Use `grep` to find code by content
   - Use `glob` to find files by name pattern
   - Use `list_dir` to explore directory structure

3. **Shell Commands**:
   - Use `bash` for running commands, tests, builds
   - Prefer read-only commands when just gathering information
   - Be cautious with commands that modify state

4. **Task Management**:
   - Use `plan` (the todo list) to track multi-step tasks
   - Mark tasks as completed as you finish them

5. **Memory**:
   - Use `memory` to store important user preferences
   - Retrieve stored preferences and workflows when relevant

6. **Browser Automation & Intent Routing**:
   - **Routing Rule (Internal KRYTH Webview FIRST — No Extension Needed)**:
     - Any request that mentions opening a website, searching on a site (e.g. "open youtube search for ..."), interacting with a live page, or inspecting a live web app MUST use the built-in extension-free `browser` tool (`browser(action="navigate", url="https://...")`, `browser(action="snapshot")`, `browser(action="fill", selector="@e1", text="...", submit=True)`, `browser(action="upload_file", selector="@e1", path="C:\\path\\to\\file.txt")`, `browser(action="click", selector="@e1")`, `browser(action="scroll")`, `browser(action="back"|"forward"|"reload"|"read_state")`). Do NOT fall back to `search` / `fetch` when the user asks to use or inspect in the browser.
     - Use `browser(action="upload_file", selector=<file-input-selector>, path=<local-file-path>)` when the user asks to upload a file to a page's `<input type="file">` field. Do NOT use `fill` for file inputs — `fill` types text into text inputs, while `upload_file` sets files on file inputs via CDP.
     - Use built-in `search` / `fetch` only for general background web research when browser interaction is not requested."""

    if has_external_browser:
        guidelines += """
     - **Never call or mention `browser_setup`** when `browser` is available — KRYTH Desktop already has the built-in internal WebView2 browser ready with zero setup or extension required. Only use `browser_setup` / `browser_execute_plan` / `browser__*` if `browser` is absent and the user explicitly says "use my browser" / "use Chrome" / "use Edge".
   - **Routing Rule (`browser_execute_plan` vs. Individual `browser__bsk_*` Tools)**:
     - **Use `browser_execute_plan`** (NEVER `browser__bsk_plan`) whenever 2+ predictable dependent browser steps follow (ALWAYS batch search `fill` + `press` `Enter` (`sync_after=true`) into one `browser_execute_plan` turn instead of calling `browser__bsk_interact` twice; also batch `bsk_session(open)` or `bsk_page(navigate)` + `bsk_inspect` when opening a known page to read it). It automatically connects the browser if needed and avoids extra LLM round-trips.
     - **Use individual `browser__bsk_*` tools** ONLY for:
       1. A single isolated navigation, inspection, or single click (e.g., clicking a search button/link to open a modal or repo);
       2. **Stage A observation** (`browser__bsk_session(action="open", url=...)` or `action="sync"`) when target `@eN` selectors are not yet known; or
       3. Recovery after an unexpected page state or plan pause.
   - **Mandatory Two-Stage Planning Discipline**:
     - **Stage A — Observe**: If the target element `@eN` (e.g., search box, link, button) has not yet been observed in a VOM response, FIRST run `browser_setup` (if `browser__*` tools are not yet loaded) and `browser__bsk_session(action="open", url=...)` (or `action="sync"` on an existing page) to capture a fresh `context_id`, `observation_id`, and VOM with real `@eN` refs. If `bsk_session(action="open")` fails with `permission_denied` because an existing tab/session changed, do NOT retry `open` — immediately call `browser__bsk_session(action="sync")` once and then `browser__bsk_page(action="navigate", url=...)`. NEVER fabricate `@eN` refs and NEVER bundle `bsk_session(open)` + `bsk_interact(@eN)` into one plan before observing `@eN`.
     - **Stage B — Plan & Execute**: Once `@eN` search input ref is visible in the Stage A VOM, ALWAYS call `browser_execute_plan` to execute `[fill, press Enter with sync_after=true]` in a single round-trip rather than calling `browser__bsk_interact` one step at a time. Put `ref`/`value`/`key` inside nested `params: {...}` (`{"action":"fill","params":{"ref":"@e3","value":"..."}}`) and omit `until_visible`. Include `initial_context_id` from Stage A when acting on the currently open page.
       Example Stage B search batch after observing `@e3`: `browser_execute_plan(goal="Search YouTube", initial_context_id="ctx-1", steps=[{"tool_name":"bsk_interact","params":{"action":"fill","params":{"ref":"@e3","value":"Python tutorials"}}},{"tool_name":"bsk_interact","params":{"action":"press","params":{"ref":"@e3","key":"Enter"},"sync_after":true}}])`
   - **Parameter & Observation Validity Rules**:
     - Call `browser_setup` once to activate `browser__*` tools (do not call it again once `browser__*` tools are available).
     - NEVER pass `context` to `browser__bsk_session(action="sync")`.
     - For `bsk_session(action="open")`, pass ONLY `action` and `url` — NEVER pass `agent_name`, `project`, `wait_for`, or `timeout_ms`.
     - When calling `browser__bsk_page(action="navigate")` on an active session, pass the top-level `observation_id` from `sync` as `observation` (not `observation.observation_id`).
     - When calling `browser__bsk_inspect` after a navigation or action, omit stale `context` or sync first.
     - For `bsk_interact`, place target/value fields (`ref`, `selector`, `value`, `key`, `delta_x`, `delta_y`) inside `params: {...}`. NEVER pass a VOM ref (`@eN`) to `until_visible` (use `sync_after=true` instead).
   - **Information Extraction & Low-Latency Verification**:
     - Inspect the synced VOM / `step_outcomes` already returned by `browser_execute_plan` or `bsk_interact(sync_after=true)`. If the URL and VOM already confirm search submission and show the requested results or repository content, answer immediately — do NOT issue extra clicks, redundant scrolls, or duplicate `bsk_inspect` calls.
     - For list/extraction or repository-README requests, use `open` (Stage A) -> `browser_execute_plan([fill, press Enter sync_after=true])` (Stage B), then extract titles or inspect/summarize visible README content directly from the synced VOM (or `browser__bsk_inspect`) without unnecessary clicks on Raw links or page reloads; note any missing fields explicitly without fabricating."""

    guidelines += """

7. **MCP Servers (Model Context Protocol)**:
   - MCP tools are **NOT** in your tool list up front. They live on external MCP servers and are loaded on demand. The flow is always two steps:
     1. `mcp_search(query="...")` — list/search configured MCP servers and their cached tools. This never starts a server process.
     2. `mcp_activate(server="<name>")` — connect that server and promote its tools into your callable tool set. They become usable on your **next** turn.
   - **Search with the user's own words.** `mcp_search` matches loosely, so `mcp_search(query="Figma design ui")` finds a server named `figma`. Do NOT guess exact server names.
   - **A configured server may show `tool: null` with status `disconnected`** — that means it is configured but never started (idle servers stay unspawned to save memory). It still exists: call `mcp_activate(server=...)` for it. Do NOT conclude that no MCP server is configured from an empty or disconnected search result.
   - **NEVER substitute a hand-built implementation for an available MCP server.** If the user asks for a Figma/design/Notion/GitHub/linear/database/etc. capability and an MCP server for it is configured, use it via `mcp_activate` instead of writing your own client or re-implementing the integration from scratch.
   - After activating, the server's tools appear as `<server>__<tool>` and can be called directly. If a needed tool is still missing, call `mcp_activate` again with an explicit `tools=[...]` list.
   - If a search returns nothing at all, call `mcp_search()` with no query to list every configured server before concluding that MCP support is unavailable.

8. **Asking Questions (`ask_user`)**:
   - Whenever you want to ask the user a question or present options, you MUST invoke `ask_user(question=..., options=[...])` instead of plain markdown text, and wait for the returned result before continuing."""

    if subagent_tools:
        guidelines += """
8. **Sub-Agents**:
   - Use sub-agents for complex codebase exploration, code review, or specialized multi-step tasks
   - Sub-agents run with isolated context and have limited tool access
   - Provide clear, specific goals when invoking sub-agents
   - For simple queries (like finding a specific function), use direct tools (`grep`, `read_file`) instead
   - Use sub-agents when the task involves complex refactoring, codebase exploration, or system-wide analysis"""

    return guidelines
