# KRYTH Desktop product specification

Status: target product scope; this document does not imply that listed behavior is implemented. Current evidence is in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

## Product
KRYTH Desktop is a Windows-first coding workspace around the existing KRYTH Python runtime. It combines project navigation, editing, interactive terminal, and inspectable agent work in one native shell. The desktop must not replace the `kryth` CLI or Python package.

## Primary workflows
1. Open a local project and browse files.
2. Edit/save files with conflict detection and reviewable diffs.
3. Start or resume a real KRYTH session and observe actual plans, tools, approvals, results, and errors.
4. Approve or deny proposed tools at the Python `ApprovalManager` boundary.
5. Use an independent interactive terminal and safe Git views.
6. Recover sessions and local workspace state after restart.

## Modes
ASK answers without file changes; PLAN inspects and proposes; EDIT uses existing tools with required approvals; AUTO follows configured policy and never weakens it. These semantics must be implemented and tested against the Python execution layer before modes are advertised as available.

## Quality requirements
Windows 10/11 first, keyboard-operable, high-DPI aware, failure-transparent, and visually consistent with the KRYTH monochrome identity. Do not display a control as complete unless it has a working path and acceptance evidence.

## Release boundary
v1.0 requires the acceptance gates in the master release directive, including real Python integration, safe editing, process cleanup, clean install/upgrade/uninstall, and preserved CLI/PyPI behavior.
