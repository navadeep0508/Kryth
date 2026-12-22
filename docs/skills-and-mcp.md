# Skills & MCP Integrations

## Open Agent Skills
- `skill_search` discovers installed `SKILL.md` skills using frontmatter metadata without loading full bodies.
- `skill_plan` orders applicable skills for a task.
- `skill_load` loads full skill instructions or bundled resources lazily.
- Manage installed skills in **Skills & Plugins** using the shared `36×20px` Switch.

## Model Context Protocol (MCP)
- `mcp_search` searches configured external MCP servers without spawning idle processes.
- `mcp_activate` connects a configured server and promotes its tools into the active registry.
- Built-in live-only browser tools are marked `builtin=True, configured=False, activatable=False` and are clearly distinguished from configured external MCP servers.
