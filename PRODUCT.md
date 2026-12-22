# KRYTH Desktop — Product Truth

## What it is
KRYTH Desktop is a Windows-first AI coding workspace. It pairs a local project workspace with an inspectable Python agent runtime. The desktop shell is Tauri v2 + Rust + React/TypeScript on WebView2.

## Who uses it
Developers and technical operators who want an agent to read a workspace, plan work, edit files, run checks, and browse the web under visible human control.

## Core workflows
1. **Start a task**: pick a workspace, choose a model and approval mode, describe the task in the composer.
2. **Watch execution**: follow a compact timeline of reasoning, tool calls, file edits, approvals, and final responses.
3. **Approve risky actions**: approvals come from the Python backend. The frontend shows the request and sends the user's decision. It never enforces approval rules.
4. **Inspect results**: open changed files, diffs, diagrams, artifacts, background tasks, and the managed browser in the right panel.
5. **Control the browser**: start the managed Chromium browser, navigate, use Ask KRYTH element selection, and see when the agent is actively controlling a page.
6. **Manage providers and keys**: connect model providers in Models & Keys. Keys go to the backend; the frontend never logs or keeps service tokens.
7. **Extend the agent**: install skills and MCP servers explicitly. No hidden auto-installs.
8. **Recover**: see bridge state, retry, restart the sidecar, and read clear error messages.

## Runtime boundaries
- Python owns agent reasoning, tool execution, approvals, memory, checkpoints, skills, and MCP operations.
- Rust owns process supervision, loopback authentication, ConPTY terminals, WebView2 browser surfaces, and sandboxed filesystem/Git access.
- React renders data and requests typed operations.
- The supported runtime is desktop-only: Tauri shell + headless Python WebSocket sidecar.

## Visual character
- Minimal, calm, high-craft desktop utility.
- Monochrome light palette with one accent: `#165DFF`.
- Flat surfaces separated by hairlines and spacing. No nested card-in-card clutter.
- No AI purple or pink gradients. No duplicate chrome or toolbars.
- Native Windows titlebar safe spacing so controls never clip.

## Signature elements to keep
- Collapsed execution timelines and borderless step checklists.
- `#165DFF` used sparingly for active states, focus rings, and light CSS/SVG bloom.
- Inner viewport glow border when the agent controls the browser page.
- Human-in-the-loop toggles and approval controls.
- Native window-control / titlebar safe spacing.
