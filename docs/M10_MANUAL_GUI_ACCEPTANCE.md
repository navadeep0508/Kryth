# KRYTH Desktop — M10 Manual GUI & Clean-Machine Acceptance Checklist

This checklist covers the interactive Windows GUI and clean-machine VM checks that cannot be executed from a headless/developer terminal session.

## A. Clean Windows VM Installation (No Python / Node / Rust)

- [ ] Copy `KRYTH_0.1.0_x64-setup.exe` to a clean Windows 10/11 VM without Python, Node.js, Rust, or PyInstaller.
- [ ] Run `KRYTH_0.1.0_x64-setup.exe` and verify Start Menu shortcut creation.
- [ ] Confirm `kryth-desktop.exe` and `kryth-bridge.exe` are present in the install directory.
- [ ] Launch KRYTH from the Start Menu.

## B. Interactive GUI & Agent Workflow

- [ ] Open a disposable repository via the native **Open Folder...** picker.
- [ ] Verify the File Explorer renders repository files and the status bar transitions `Connecting` -> `Ready`.
- [ ] Configure a model provider/API key and submit a real prompt.
- [ ] Observe progressive assistant text streaming, `tool_call_start`/`tool_call_complete` badges, and diff rendering.
- [ ] Trigger a shell/edit tool requiring approval; verify `ApprovalDialog` shows the command/diff/params, test **Reject** (confirm no execution), then test **Approve**.
- [ ] Switch to a second workspace; verify previous messages and pending approvals are cleared.
- [ ] Close the window; verify `kryth-bridge.exe` exits with zero orphan processes and `bridge.discovery.json` is removed.
- [ ] Reopen KRYTH and verify session recovery.

## C. Uninstall & Reinstall

- [ ] Uninstall KRYTH via Windows Settings -> Apps.
- [ ] Confirm application binaries are removed and user workspace files are untouched.
- [ ] Reinstall and verify clean launch.
