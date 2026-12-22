# Git workflow policy

- Work on the inspected branch and preserve the index, tracked edits, and untracked files.
- Never run `reset`, `clean`, force push, history rewrite, or bulk checkout over existing work.
- Before editing, inspect `git status`; before reporting, inspect the full `git diff` and untracked file list.
- Keep changes scoped and explain unrelated modifications when reviewing a mixed working tree.
- Do not commit or push unless explicitly requested. Never stage generated build output, credentials, or local environment files.
- Use a disposable worktree for risky experiments only when doing so does not omit or overwrite the current user changes.
