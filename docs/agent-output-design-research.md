# Agent Output Design Research — Compact by Default, Detailed on Demand

## 1. Problem Statement
Traditional AI coding agents dump every tool call, JSON payload, file read, and status transition as full-width cards or raw log streams. During a 20-step coding task, 80% of the viewport becomes execution noise, burying the user's question, the agent's plan, actual file diffs, and the final answer.

## 2. Three-Layer Information Architecture

| Layer | Purpose | Default Visibility | Contents |
|---|---|---|---|
| **Layer 1: Primary Conversation** | Scannable narrative of what the user asked and what the agent did & concluded | **Always visible** | User prompt, assistant prose/code, 1-line compact activity rows & grouped inspection runs, live status, concise completion summary |
| **Layer 2: Expandable Execution Details** | Deep inspection for debugging or auditing a specific step | **Collapsed by default; expand on click** | Tool parameters, stdout/stderr terminal output with preview + full view, search matches, browser action metadata, error details |
| **Layer 3: Task-Level Overview** | High-level state of multi-step work and workspace mutations | **Compact inline dock / collapsible header** | Unified Plan / TODO checklist (`X/Y completed`), grouped `Changed N files` summary with diff access, and right-panel full diff/browser host |

## 3. Design Rules Applied
- **One-line default for activities:** `30px` row height, semantic 14px Lucide icon, concise verb + resource name (`Reading package.json`), right-aligned duration (`5ms`) and status glyph.
- **Honest grouping:** Adjacent exploration steps (`read`, `glob`, `grep`, `lsp`, `list_directories`) or edit steps collapse into a single `Explored 4 files` / `Updated 2 files` summary row when ≥ 2 consecutive steps share a category.
- **No duplicate information:** File diffs appear once in the grouped File Changes summary (with click-to-expand inline diff or open in right panel) rather than repeating full file contents in every tool row.
- **Restrained color:** Neutral `#FFFFFF` / `#F2F3F5` / `#111827` / `#454D5F` / `#6B7280`; `#165DFF` reserved strictly for active/running spinners, focus rings, and interactive `Open` / `View diff` links.
