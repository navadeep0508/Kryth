# KRYTH Agent Development Workflow

All changes follow: **INSPECT -> PLAN -> IMPLEMENT -> TEST -> REVIEW -> DOCUMENT**.

1. Inspect existing Python/Rust/TS modules before modifying.
2. Plan changes against `docs/MIGRATION_PLAN.md` and `.agents/rules/`.
3. Implement with minimal, focused diffs.
4. Run `python -m pytest -q --tb=short`, `tui` tests, `apps/desktop` Vitest, and `cargo test`.
5. Never mark a milestone complete if any required test is unexecuted or failing; mark `BLOCKED` if environment-limited.
