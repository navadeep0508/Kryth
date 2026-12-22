# Phase 2 Terminal Interaction Validation

## Updated after Phase 3 audit

This record distinguishes OpenTUI test-renderer evidence from live terminal evidence. The automated interaction tests use Bun's mock terminal renderer. They do not certify Windows Terminal, PowerShell, CMD, clipboard, selection, terminal protocol teardown, or actual hover behavior.

The Phase 3 pass corrected the status mode hit region, added shared pointer and keyboard selection for modal option lists, made palette rows activate on click, bounded and wheel-scrolled the palette, and corrected status bar clipping at 110 columns. Real-terminal validation remains outstanding because no targetable Windows Terminal or console window was available and `wt.exe` is not installed in the current environment.

## Interaction inventory

| Area | Automated evidence | Status |
| --- | --- | --- |
| Status mode hit target | Click on `READY` does not open the selector; click on `mode:AUTO` does | PASS |
| Mode selector | Pointer click selects PLAN; arrow keys and Enter select PLAN | PASS |
| Model/session selectors | Pointer opens each selector and selects a populated model/session option | PASS |
| Approval actions | Pointer selects Allow once; keyboard Down + Enter selects Allow session; queue stress covers concurrent/out-of-order approvals | PASS |
| Tool expansion | Pointer click expands tool details; Ctrl+O collapses them | PASS |
| Command palette | Pointer row activation, wheel-scroll to later command, keyboard Down + Enter, Ctrl+P and Escape are tested | PASS |
| Conversation scrolling | OpenTUI scrollbox is present; live wheel and keyboard behavior not tested | UNVERIFIED |
| Nested tool output scrolling | No live nested-scroll evidence | UNVERIFIED |
| Composer pointer focus, cursor placement, clipboard, selection | Not validated in a live terminal | UNVERIFIED |
| Diff-file navigation | No file-navigation action is implemented in this view | UNSUPPORTED |
| Plan-step navigation | No step-navigation action is implemented in this view | UNSUPPORTED |
| Context detail interaction | Context meter renders; no detail selector action is exposed | UNSUPPORTED |
| Notification actions | Notifications are informational; no dismiss/navigation action is exposed | UNSUPPORTED |
| Help/config panels | Command-opened, but live scrolling and mouse behavior are unverified | UNVERIFIED |
| Ctrl+C interruption | Mock input sends an interrupt for an active turn; second-press exit escalation has no passing test | UNVERIFIED |
| Terminal resize | Mock renderer renders tested sizes; live resize behavior is unverified | UNVERIFIED |
| Clipboard/text selection/mouse protocol cleanup | Requires host terminal | UNVERIFIED |

## Live terminal matrix

| Host | 80×24 | 100×30 | 120×36 | 160×45 |
| --- | --- | --- | --- | --- |
| Windows Terminal + PowerShell | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| Windows Terminal + CMD | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| Standard PowerShell console | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |

No real-terminal screenshots were captured. See [Phase 3 certification](PHASE3_WINDOWS_TERMINAL_CERTIFICATION.md) for environment details, manual steps, and the current release gate.

## Automated results for the Phase 3 run

- `rtk bun run typecheck` — passed.
- `rtk bun test` — 24 passed, 0 failed.
- `rtk run python -m pytest -q --tb=short` — 497 passed, 1 skipped on the final run.
- Bridge service/contract tests — 13 passed.
- CLI help, run help, bridge help, and bridge metadata — passed.
- `git diff --check` — reports a pre-existing trailing whitespace line in `.agents/skills/run-tests/SKILL.md:15`; Git also reports LF-to-CRLF conversion warnings for existing dirty files.
- Streaming benchmark (five runs): event-processing median 127.4 ms, worst 129.7 ms; render median 8.3 ms, worst 9.9 ms; heap delta displayed as 0.00 MB in each run.

The first full Python run emitted a pytest-asyncio default fixture-scope deprecation and two intermittent Windows Proactor pipe-deallocation warnings. The deprecation was fixed by setting the fixture loop scope to `function`. The Proactor warning did not recur in the isolated affected test or the final full-suite run; its lifecycle cause remains unresolved.

## Manual validation steps

Use a disposable workspace with a configured KRYTH account. Run `kryth` in each host. At every size in the matrix above, capture the actual terminal and test:

1. Hover/click model, session, and mode labels; choose an option with both pointer and keyboard, then Escape without selecting.
2. Resolve approval prompts by clicking each action and by arrow keys/Enter. Exercise concurrent requests and reverse-order resolution.
3. Click and keyboard-toggle tool details; wheel-scroll a long conversation and long tool output separately.
4. Click/focus the composer, enter and edit multiline text, paste, and confirm terminal copy selection does not insert text into the prompt.
5. Use the command palette with filtering, arrow keys, Enter, Escape, row clicks, and wheel scrolling.
6. Exercise help/config scrolling and any supported context, diff, plan, and notification actions; record static views as unsupported.
7. Start a long operation and press Ctrl+C once; test exit escalation separately while idle and during work.
8. Resize while running. Check clipping, prompt visibility, selected rows, Unicode, and ASCII fallback.
9. Exit normally, interrupt, and close unexpectedly; verify cursor, echo, alternate screen, and mouse-reporting restoration.

Save genuine screenshots and notes under `docs/validation-evidence/phase3/`. The Phase 3 report contains an evidence checklist.

## Release decision

The implementation has stronger automated interaction coverage, but Phase 2 is not a Windows terminal certification. Host-specific interaction, terminal cleanup, clipboard/selection, and genuine screenshot evidence remain unverified.
