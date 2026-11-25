from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tools.base import Tool


def get_tool_guidelines_section(tools: list["Tool"]) -> str:
    """Generate tool usage guidelines."""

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


    if subagent_tools:
        guidelines += "\n## Sub-Agents\n\n"
        for tool in subagent_tools:
            description = tool.description
            if len(description) > 100:
                description = description[:100] + "..."
            guidelines += f"- **{tool.name}**: {description}\n"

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
   - **Routing Rule (Browser vs. Built-in Research)**:
     - Any request that mentions opening a website, interacting with a live page, or explicitly says "use my browser" / "using the browser" / "open ...", or inspecting a specific site/repository MUST use browser tools (`browser_setup`, `browser_execute_plan`, `browser__*`). Do NOT fall back to `search` / `fetch` when the user asks to use or inspect in the browser — if `browser_setup` fails because the browser or extension is disconnected, stop and report the setup/connection instructions instead of substituting `search` / `fetch`.
     - Use built-in `search` / `fetch` only for general background web research when browser interaction is not requested.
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

    if subagent_tools:
        guidelines += """
6. **Sub-Agents**:
   - Use sub-agents for complex codebase exploration, code review, or specialized multi-step tasks
   - Sub-agents run with isolated context and have limited tool access
   - Provide clear, specific goals when invoking sub-agents
   - For simple queries (like finding a specific function), use direct tools (`grep`, `read_file`) instead
   - Use sub-agents when the task involves complex refactoring, codebase exploration, or system-wide analysis"""

    return guidelines
