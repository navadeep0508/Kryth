# Agent Output Architecture & Event Normalization

## 1. Authoritative Backend Data Flow

```
kryth-bridge (Python)
  ├─ agent_start          ──▶ open/attach streaming assistant turn, agentRunning = true
  ├─ reasoning_delta      ──▶ append to active assistant.reasoning
  ├─ reasoning_complete   ──▶ record reasoningDurationMs
  ├─ text_delta           ──▶ append to active assistant.text
  ├─ text_complete        ──▶ finalize text stream (keep agentRunning true until agent_end)
  ├─ assistant_final      ──▶ ensure authoritative final text is present
  ├─ tool_call_start      ──▶ upsert KrythToolCallItem by call_id (no duplicates)
  ├─ tool_call_complete   ──▶ resolve status, output, error, diff, exitCode, durationMs (tc.duration_ms ?? metadata.duration_ms)
  ├─ file_changes_summary ──▶ merge confirmed FileDiffAttachment entries into changedFiles
  ├─ plan_updated         ──▶ replace planSteps preserving id, title, status
  ├─ agent_end            ──▶ agentRunning = false, capture RunSummary (execution_status, usage, files_inspected, files_modified, tests_passed, interruption_reason)
  └─ agent_error / error  ──▶ agentRunning = false, append structured system error
```

## 2. Frontend Normalization Layer (`apps/desktop/src/services/agentActivity.ts`)
To keep `KrythExecutionView` clean and testable, a dedicated normalization module handles:
1. **Tool Classification:** Maps `toolKind` and `name` into semantic categories (`file`, `search`, `terminal`, `analysis`, `browser`, `plan`, `agent`, `other`) with human-readable present/past labels (`Reading` / `Read`, `Searching` / `Searched`, `Running` / `Ran`, `Editing` / `Edited`, `Browsing` / `Browsed`).
2. **Chronological Grouping:** Groups consecutive `explore` (`read`, `glob`, `grep`, `lsp`) or `edit` calls within a turn while preserving exact `callId` identity and chronological order.
3. **Safe Parameter Formatting:** Extracts primary target (`path`, `command`, `pattern`, `url`, `query`) for the 1-line row, and formats secondary arguments cleanly without dumping raw JSON blobs by default.
4. **File Change Aggregation:** Derives a deduplicated, sorted list of changed files (`created`, `modified`, `deleted`) with `+additions` / `-deletions` counts from `changedFiles`.

## 3. UI Component Hierarchy
- `KrythExecutionView.tsx`: Owns conversation scroll container (smart near-bottom auto-scroll + `"Jump to latest"` pill), Layer 3 task overview (`KrythPlanChecklist`, `KrythFileChangesSummary`), Layer 1 message thread, and `KrythRunSummaryFooter`.
- `ActivityRow` & `ToolGroupRow`: Compact 1-line rows with Layer 2 expandable details (formatted args, terminal output preview + full-output toggle, copy button, error box).
- `KrythPlanChecklist`: Unified compact plan/TODO component (`Implementation plan · X/Y completed`) with `pending`, `in_progress`, `completed`, `failed`, and `cancelled` states.
- `KrythFileChangesSummary`: Grouped file-change list (`Changed N files · +A / -D`) with inline expandable unified diff preview and one-click `Open` to view in `KrythRightPanel`.
