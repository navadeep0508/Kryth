# Coding standards policy

- Follow conventions in the touched module; avoid repository-wide reformatting.
- Keep public DTOs explicit, versioned where they cross process boundaries, and validated at ingress.
- Prefer small functions with typed inputs/outputs and explicit error paths. Do not suppress failures to keep the UI appearing healthy.
- Keep secrets out of errors, logs, snapshots, URLs, and frontend persistence. See `CREDENTIALS_NEVER_LOGGED.md`.
- Add tests for behavior changes, not implementation trivia. Test Windows paths and process behavior when code is Windows-facing.
- Review `git diff --check` and the complete diff; preserve unrelated changes and formatting.

## Definition of done
Behavior is documented at its public boundary, error states are visible, relevant tests pass, and no unverified behavior is described as complete.
