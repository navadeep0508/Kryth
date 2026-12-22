# KRYTH Agent Tool Recovery

## Execution & Failure Classification

`tools/registry.py` (`ToolRegistry.invoke`) centralizes validation, boundary checks, duplicate-call prevention, timeout cancellation, error classification, and standardized metadata stamping.

### Error Categories (`tools/core/error_recovery.py`)

Regex-matched case-insensitively with `TIMEOUT` prioritized over `NETWORK`:

- `SHELL_MISMATCH` (including PowerShell 5.x `&&` / `||` statement separator errors)
- `DUPLICATE_INVOCATION` (`RETRY_BLOCKED`)
- `WORKDIR_NOT_FOUND`, `INVALID_PATH`, `RESOURCE_NOT_FOUND`, `STALE_RESOURCE`
- `ARGUMENT_PARSING_ERROR`, `COMMAND_NOT_FOUND`, `PERMISSION_DENIED`, `EXPECTED_REJECTION`
- `UNSUPPORTED_OPERATION`, `SYNTAX`, `IMPORT_ERROR`, `DEPENDENCY_ERROR`, `CONFIGURATION_ERROR`
- `TIMEOUT_ERROR`, `NETWORK`, `API_INCOMPATIBILITY`, `APPLICATION_RUNTIME_ERROR`, `SHELL`, `UNKNOWN`

### Duplicate-Call Prevention

- Fingerprint key: `operation_fingerprint(tool_name, params) + ":" + resolved_cwd` (via `tools/core/failure_learning.py`, redacted before hashing).
- Non-retryable failures and failures occurring twice identically are blocked on subsequent identical invocations with `status="RETRY_BLOCKED"`, `error_category="DUPLICATE_INVOCATION"`, and the exact original error preserved.
- Allowed operations: changed arguments, different tools, repeated successful read-only calls, and retries after `registry.clear_failure_history()`.
