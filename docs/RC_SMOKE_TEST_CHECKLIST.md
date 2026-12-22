# KRYTH CLI Release Candidate — Manual Interactive Smoke-Test Checklist

Run this checklist in **Windows Terminal (PowerShell)**, **Windows Terminal (CMD)**, and **Standalone PowerShell** before marking the release candidate as Production Ready.

## Environments
- [ ] Windows Terminal + PowerShell
- [ ] Windows Terminal + CMD
- [ ] Standalone PowerShell (ConHost)

## Interactive Checks
1. **Startup & Wordmark**
   - [ ] Run `kryth` in an empty directory and in a large repo.
   - [ ] Verify `◆ KRYTH` header, active model/provider, `cwd`, and status bar render cleanly without wrapping.
2. **Input, Multiline & Paste**
   - [ ] Type text, press `Shift+Enter` (or `Ctrl+J`) for multiline, verify `NL` line-count indicator.
   - [ ] Paste a 20+ line code block; verify no dropped characters or unintended submission.
   - [ ] Type `@` and verify file autocomplete popup; press `Tab`/`Enter` to insert; press `Esc` to dismiss.
   - [ ] Type `/` and press `Ctrl+P` to open Command Palette; filter and press `Esc` to close.
3. **Tool Execution & Tree-Sitter Highlighting**
   - [ ] Ask KRYTH to read a `.py` or `.ts` file; press `Ctrl+O` to expand and verify syntax highlighting and line numbers.
   - [ ] Run a terminal command; verify `cwd`, exit code, and collapsed/expanded output.
   - [ ] Edit a file; verify `+N -M` summary and `[APPLIED]` diff view.
4. **Approvals & Modes**
   - [ ] Trigger a tool requiring approval; verify reason, `Directory:`, command/files, risk level, and `Y`/`A`/`N`/`Up`/`Down`/`Enter`/`Esc`.
   - [ ] Press `Shift+Tab` to cycle modes (`AUTO` -> `MANUAL` -> `PLAN` -> `ACCEPT EDITS`).
5. **Scrolling, Resize & Interrupts**
   - [ ] Scroll up in a long conversation while streaming; verify scroll position is preserved (not force-scrolled).
   - [ ] Resize window to narrow (~50 cols), standard (80 cols), and wide (120+ cols); verify no clipping or crash.
   - [ ] Test `KRYTH_ASCII=1 kryth` to verify ASCII fallback glyphs (`[+]`, `*`, `+`, `x`, `!`).
   - [ ] Press `Esc` mid-turn to interrupt; press `Ctrl+C` while idle for clean exit with no orphan `python` processes.
