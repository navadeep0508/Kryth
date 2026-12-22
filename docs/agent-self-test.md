# KRYTH Agent Self-Test (`agent_self_test`)

## Usage

```powershell
python -m tools.core.agent_self_test
```

## Scope & Safety

- Uses `.kryth/agent-test-temp/` relative to the verified repository root (contained via `utils.paths.is_within`).
- Explicitly excludes browser tools and never modifies `package.json`, lockfiles, or unrelated files.
- Guaranteed `try/finally` cleanup removes `.kryth/agent-test-temp/` (only if created by the run), deletes the temporary memory key with read-back verification, stops any test-created terminal sessions, and records before/after `git status --short`.
- Enforces `PASS + FAIL + BLOCKED + UNTESTED + NOT_APPLICABLE == TOTAL`.

## Categories Covered

1. Workspace initialization & path containment
2. Planning (`plan`)
3. Memory CRUD (`list`, `set` + read-after-write, `get`, `delete` + read-after-delete)
4. Skills discovery & loading (`skill_search`, `skill_load`)
5. Filesystem (`write`, `read`, `edit`, `list_directories`, `glob`, scoped `grep`)
6. Duplicate-call prevention (`RETRY_BLOCKED`)
7. Shell compatibility detection (PowerShell 5.1 `&&`)
8. Test runner framework detection (Python `pytest` + desktop `vitest`)
9. Terminal listing (`terminal_list`)
10. Honest `BLOCKED` / `NOT APPLICABLE` reporting for offline-unavailable integrations (`mcp`, `browser`, live LLM subagents, live network search/fetch)
