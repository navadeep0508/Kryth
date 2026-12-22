# Testing policy

- `NO_FAKE_TESTS.md` and `TESTS_NEVER_REGRESS.md` are canonical for honesty and regression gates.
- Record commands, exit codes, counts, and blockers. A timeout or missing package is `Blocked`, not `Passed`.
- Unit mocks are allowed only for isolated unit tests. Production integration acceptance must exercise the real bridge/runtime.
- Keep destructive tests in disposable temporary workspaces; never point cleanup at the user's project or data directory.
- Run the nearest test after a change, then required layer regression gates. Never edit a test solely to silence a real regression.
- Distinguish `Implemented`, `Tested`, and target-environment `Verified` in status reports.
