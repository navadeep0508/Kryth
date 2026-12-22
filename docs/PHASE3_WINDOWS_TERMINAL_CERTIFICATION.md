# KRYTH Phase 3 — Windows Terminal Interaction Certification

## Certification outcome

Automated behavior has been expanded and regression-tested. Real Windows terminal certification is **UNVERIFIED**: this run had no targetable Windows Terminal, classic console, or terminal window, and `wt.exe` is unavailable. No actual terminal screenshots were captured. Test-renderer results below are not presented as host certification.

## Environment

| Item | Observed value | Status |
| --- | --- | --- |
| OS | Microsoft Windows NT 10.0.26200.0 | PASS |
| PowerShell invoked by validation commands | 5.1.26100.9711 | PASS |
| CMD executable | `C:\Windows\system32\cmd.exe`; `ver` reports 10.0.26200.9711 | PASS |
| Windows Terminal | `wt.exe` not found; no targetable terminal window | UNVERIFIED |
| Standard PowerShell console | No targetable console window in the UI inventory | UNVERIFIED |
| Runtime used for TUI checks | Bun 1.3.13; OpenTUI test renderer | PASS |
| Bun / Python tests | Run on the same Windows host; no real terminal attached to the test renderer | PASS |

Terminal app versions and live shell sessions were not available to inspect. PowerShell and CMD versions above identify the host executables, not a tested terminal host.

## Interaction results

Statuses refer to the evidence named in each row. `PASS` means the automated test exercised the named path in Bun's mock terminal renderer; it does not imply real-terminal certification.

| Interaction | Status | Evidence / limitation |
| --- | --- | --- |
| Status bar mode hit testing | PASS | Mouse test clicks neighboring `READY` without opening the selector, then clicks visible `mode:AUTO` and opens it. |
| Mode selector pointer selection | PASS | Clicks PLAN and observes `set_mode(plan)`. |
| Mode selector keyboard parity | PASS | Arrow navigation + Enter selects PLAN; existing Shift+Tab cycling test passes. |
| Model selector pointer selection | PASS | Populated model list, click on `openai/gpt-5`, observes `set_model`. |
| Session selector pointer selection | PASS | Populated session list, click on another session, observes `resume_session`. |
| Approval action pointer selection | PASS | Click on Allow once sends the matching approval response. |
| Approval action keyboard selection | PASS | Down + Enter selects Allow session. |
| Concurrent approvals | PASS | Existing stress test covers ten concurrent approvals, out-of-order resolution, duplicate/stale IDs, and cleanup. |
| Command palette row activation | PASS | Click on `/help` opens KRYTH HELP. |
| Command palette keyboard activation | PASS | Ctrl+P, Down, Enter executes the selected command; Escape close is covered. |
| Command palette wheel scrolling | PASS | Wheel to a later row and click executes `/doctor`. |
| Command palette text filtering | UNVERIFIED | Filter input is present; no dedicated filter regression test was added. |
| Tool detail expansion | PASS | Click expands; Ctrl+O collapses the same details. |
| Conversation scrolling | UNVERIFIED | Scrollbox exists; live pointer wheel/keyboard position and streaming preservation were not exercised. |
| Nested tool-output scrolling | UNVERIFIED | No test establishes nested wheel routing or scroll independence. |
| Composer pointer focus, cursor placement, text editing, multiline input | UNVERIFIED | Requires terminal interaction; no dedicated mock pointer-focus test. |
| Clipboard paste and terminal text selection | UNVERIFIED | Host clipboard and terminal selection were unavailable. |
| Ctrl+C active-turn interruption | PASS | Mock Ctrl+C sends one `interrupt` command. |
| Ctrl+C second-press exit escalation | UNVERIFIED | A mock repeat test did not activate the documented exit path; physical key-repeat behavior needs live verification. |
| Diff file navigation | UNSUPPORTED | Diff content is rendered, but the view has no file-navigation control. |
| Plan-step navigation | UNSUPPORTED | Plan steps are rendered as static text; no step-navigation action is exposed. |
| Context detail action | UNSUPPORTED | Context meter is rendered; no separate detail selector/action is exposed. |
| Notification action | UNSUPPORTED | Notices are informational; no dismiss or navigation action is exposed. |
| Help/config pointer behavior and scrolling | UNVERIFIED | Command paths exist; no live terminal scrolling/pointer evidence. |
| Terminal resize | UNVERIFIED | Test renderer exercised several sizes; live resize was not available. |
| Hover | UNVERIFIED | Mock hover feedback exists; terminal host reporting is not established. |
| Mouse protocol enable/cleanup | UNVERIFIED | Requires observing real startup, normal exit, Ctrl+C, exception, and bridge termination. |
| Unicode and ASCII fallback | UNVERIFIED | Unicode text appears in test frames; actual terminal glyph coverage and ASCII fallback were not tested. |

## Windows terminal and size matrix

No terminal combination was exercised interactively. Each cell is `UNVERIFIED` rather than a mock-renderer pass.

| Host | 80×24 | 100×30 | 120×36 | 160×45 |
| --- | --- | --- | --- | --- |
| Windows Terminal + PowerShell | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| Windows Terminal + CMD | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| Standard PowerShell console | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |

The Bun renderer did render 40×12, 80×24, 100×30, 110×60, 120×36, and 140×40 cases in tests. This is layout evidence only; 100×30, 120×36, and 160×45 were not all captured as real terminal states.

## Screenshot evidence

| Required screenshot | Status | Evidence |
| --- | --- | --- |
| Initial interface | UNVERIFIED | No genuine terminal screenshot captured. |
| Active conversation | UNVERIFIED | No genuine terminal screenshot captured. |
| Model selector | UNVERIFIED | No genuine terminal screenshot captured. |
| Execution-mode selector | UNVERIFIED | No genuine terminal screenshot captured. |
| Approval prompt | UNVERIFIED | No genuine terminal screenshot captured. |
| Expanded tool details | UNVERIFIED | No genuine terminal screenshot captured. |
| Command palette | UNVERIFIED | No genuine terminal screenshot captured. |
| Diff view | UNVERIFIED | No genuine terminal screenshot captured. |
| Long conversation | UNVERIFIED | No genuine terminal screenshot captured. |
| 80×24 layout | UNVERIFIED | No genuine terminal screenshot captured. |

No files were added under `docs/validation-evidence/phase3/`. Capture these actual terminal states there during manual validation.

## Warning investigation

| Warning | Status | Finding |
| --- | --- | --- |
| React `act(...)` | PASS | Warnings came from renderer teardown and the benchmark render occurring outside `act`. Those updates are now wrapped. Targeted interaction tests and the full Bun run emitted no React `act` warning. |
| OpenTUI Tree-sitter initialization | UNVERIFIED | Full Bun runs can emit `Could not highlight because of initialization error`; OpenTUI then renders plain text. A direct Bun `TreeSitterClient` one-shot TypeScript highlight succeeded and returned syntax tokens, confirming the installed parser/worker can highlight in this host. The test-renderer initialization warning's exact lifecycle cause remains undetermined, and no live CLI syntax-highlight screenshot was available. |
| pytest-asyncio fixture-scope deprecation | PASS | `pyproject.toml` now explicitly sets `asyncio_default_fixture_loop_scope = "function"`, matching the intended function-level test isolation. The final full suite emitted no deprecation warning. |
| Windows Proactor pipe deallocation | UNVERIFIED | The first full Python run emitted two `BaseSubprocessTransport` / `_ProactorBasePipeTransport` unraisable warnings from closed pipe `fileno()` calls. The isolated test named in that run passed without warnings; a second full run also passed without warnings. The intermittent lifecycle source was not identified and is not claimed fixed. |

The fallback message is expected OpenTUI behavior on a failed highlighter initialization, but a visible fallback does not prove that highlighting works in the KRYTH live CLI. Direct API highlighting is positive local evidence; Windows terminal rendering remains unverified.

## Automated regression results

| Check | Result | Evidence |
| --- | --- | --- |
| TypeScript | PASS | `rtk bun run typecheck` completed successfully. |
| Bun TUI suite | PASS | Final `rtk bun test`: 24 passed, 0 failed, 100 assertions. |
| Python suite | PASS | Final `rtk run python -m pytest -q --tb=short`: 497 passed, 1 skipped, no warnings. |
| Bridge service / contract | PASS | 13 passed. |
| CLI help and run help | PASS | `main.py --help` and `main.py run --help` exit successfully. |
| Bridge metadata and help | PASS | `kryth.bridge --describe` returned protocol 1.0 metadata; `--help` exit succeeded. |
| `git diff --check` | FAIL | Existing dirty `.agents/skills/run-tests/SKILL.md:15` contains trailing whitespace. Git also reports existing LF-to-CRLF working-copy warnings. No cleanup was performed because this is pre-existing work. |
| Streaming benchmark | PASS | Five isolated runs; details below. |

### Streaming benchmark

Workload per run: 1,000 `text_delta` events over 100 history entries and 20 tools. Five sequential runs of the existing benchmark produced:

| Run | Event processing | Render | Heap delta displayed by test |
| --- | ---: | ---: | ---: |
| 1 | 127.1 ms | 8.3 ms | 0.00 MB |
| 2 | 127.4 ms | 8.3 ms | 0.00 MB |
| 3 | 127.8 ms | 8.1 ms | 0.00 MB |
| 4 | 129.7 ms | 9.9 ms | 0.00 MB |
| 5 | 122.4 ms | 8.8 ms | 0.00 MB |
| Median | 127.4 ms | 8.3 ms | 0.00 MB displayed |
| Worst | 129.7 ms | 9.9 ms | 0.00 MB displayed |

The heap metric rounds to two decimal places; `0.00 MB` is the printed precision, not a claim of exactly zero allocation. All five runs passed the benchmark's existing 2,000 ms event and 1,500 ms rendering thresholds. No dropped events were reported by this benchmark. It does not cover long-running live tools, terminal resize load, or live bridge streaming.

## Manual certification procedure

Run KRYTH in Windows Terminal with PowerShell, Windows Terminal with CMD, and a standard PowerShell console where available. Repeat each applicable test at 80×24, 100×30, 120×36, and 160×45. Save real captures under `docs/validation-evidence/phase3/` with terminal, shell, dimensions, and test name in each filename.

For every host/size pair, record the terminal and shell versions, mouse click and wheel results, keyboard navigation, approval and selector outcomes, palette filtering and activation, conversation/nested scrolling, composer focus/cursor/editing, clipboard paste, text selection, resize behavior, Ctrl+C interruption/exit, Unicode/ASCII behavior, and normal/interrupted/unexpected shutdown cleanup. Include screenshots for the ten states listed above. Use a disposable workspace and a harmless read-only task when driving the application.

## Files changed for this certification work

- `tui/src/components/StatusBar.tsx` — precise mode hit testing and width-aware shortcut rendering.
- `tui/src/components/ModalOverlay.tsx` — shared pointer/keyboard option-list interaction and bounded palette list.
- `tui/src/App.tsx` — modal terminal-height propagation used by the bounded palette.
- `tui/tests/tui.test.tsx` — selector, palette, mode hit-region, approval, and Ctrl+C regression coverage; React renderer teardown wrapped in `act`.
- `tui/tests/phase3_validation.test.tsx` — benchmark renderer update wrapped in `act`.
- `pyproject.toml` — explicit pytest-asyncio fixture loop scope.
- `docs/PHASE2_TERMINAL_VALIDATION.md` — updated evidence and manual handoff.
- `docs/PHASE3_WINDOWS_TERMINAL_CERTIFICATION.md` — this report.

The workspace already contained extensive unrelated uncommitted CLI/desktop work before this certification pass. Those files were left in place; in particular, the Python engine and bridge protocol were not modified.

## Remaining blockers

- No Windows Terminal, CMD, or standard console was targetable from this run; `wt.exe` is absent.
- All live terminal size cells, screenshots, clipboard/selection, terminal mouse-protocol cleanup, and terminal-specific resize behavior remain `UNVERIFIED`.
- Ctrl+C interrupt is tested in the mock renderer; second-press exit escalation remains `UNVERIFIED` after the mock did not reproduce it.
- Diff navigation, plan navigation, context details, and notification actions are `UNSUPPORTED` in the current component tree.
- Tree-sitter test-renderer initialization and intermittent Proactor pipe warnings need lifecycle follow-up.
- `git diff --check` remains blocked by trailing whitespace in a pre-existing dirty skill file.

## Release-readiness decision

Automated changes are regression-tested, but Phase 3 cannot be certified without manual or automated access to the actual Windows terminals and genuine screenshots. Do not claim real-terminal mouse support until the matrix and cleanup checks are completed.

PARTIALLY VERIFIED — SOME TERMINAL COMBINATIONS UNTESTED
