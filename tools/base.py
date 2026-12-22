from __future__ import annotations
import abc
from pathlib import Path
from pydantic import BaseModel, ValidationError
from pydantic.json_schema import model_json_schema
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable

from config.config import Config

class ToolKind(str, Enum):
    READ = "read"
    WRITE = "write"
    BASH = "bash"
    NETWORK = "network"
    MEMORY = "memory"
    MCP = "mcp"
    GIT = "git"
    SUBAGENT = "subagent"


class ExecutionStatus(str, Enum):
    ACTION_EXECUTED = "ACTION_EXECUTED"
    STATE_VERIFIED = "STATE_VERIFIED"
    TASK_COMPLETED = "TASK_COMPLETED"
    ACTION_FAILED = "ACTION_FAILED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    TASK_BLOCKED = "TASK_BLOCKED"
    TASK_AWAITING_APPROVAL = "TASK_AWAITING_APPROVAL"
    TASK_VERIFICATION_REQUIRED = "TASK_VERIFICATION_REQUIRED"
    TASK_PARTIAL = "TASK_PARTIAL"


class InterruptionType(str, Enum):
    """Why an execution was interrupted, so resumption can resume from the right step."""

    USER_CANCELLED = "USER_CANCELLED"
    TOOL_TIMEOUT = "TOOL_TIMEOUT"
    CONNECTION_FAILED = "CONNECTION_FAILED"
    CONTEXT_LIMIT_REACHED = "CONTEXT_LIMIT_REACHED"
    EXECUTION_INTERRUPTED = "EXECUTION_INTERRUPTED"
    TASK_COMPLETED = "TASK_COMPLETED"


class ContextBudgetExceeded(Exception):
    """Raised when the model context window would be exceeded by the current request.

    Distinct from MemoryError (process RAM exhaustion) and from provider-side
    request rejection. Preserves the original request estimate and context window
    so the caller can decide whether to compress, prune, or surface the error.
    """

    def __init__(
        self,
        message: str,
        *,
        estimated_tokens: int | None = None,
        context_window: int | None = None,
        cause: str | None = None,
    ):
        super().__init__(message)
        self.estimated_tokens = estimated_tokens
        self.context_window = context_window
        self.cause = cause  # "provider_rejection" | "local_exhaustion" | None

@dataclass
class FileDiff:
    path: Path
    old_content: str
    new_content: str

    is_new_file: bool = False
    is_deletion: bool = False

    def create_diff(self) -> str:

        import difflib

        old_lines = self.old_content.splitlines(keepends=True)
        new_lines = self.new_content.splitlines(keepends=True)

        if old_lines and not old_lines[-1].endswith('\n'):
            old_lines[-1] += '\n'
        if new_lines and not new_lines[-1].endswith('\n'):
            new_lines[-1] += '\n'
        
        old_name = '/dev/null' if self.is_new_file else str(self.path)
        new_name = '/dev/null' if self.is_deletion else str(self.path)

        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=old_name,
            tofile=new_name,
        )

        return "".join(diff)

@dataclass
class ToolResult:
    success: bool
    output: str
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    # if files are long, we have to truncate.
    truncated: bool = False
    diff: FileDiff | None = None
    exit_code: int | None = None
    execution_status: ExecutionStatus | None = None
    verification: dict[str, Any] = field(default_factory=dict)
    action_executed: bool | None = None
    state_changed: bool | None = None
    expected_state_verified: bool = False
    user_objective_completed: bool = False

    def __post_init__(self) -> None:
        if self.execution_status is None:
            self.execution_status = (
                ExecutionStatus.ACTION_EXECUTED if self.success else ExecutionStatus.ACTION_FAILED
            )
        if self.action_executed is None:
            explicit = self.metadata.get("action_executed")
            if isinstance(explicit, bool):
                self.action_executed = explicit
            else:
                self.action_executed = self.execution_status in {
                    ExecutionStatus.ACTION_EXECUTED,
                    ExecutionStatus.STATE_VERIFIED,
                    ExecutionStatus.TASK_COMPLETED,
                    ExecutionStatus.VERIFICATION_FAILED,
                }
        if self.state_changed is None:
            changed = self.verification.get("state_changed")
            self.state_changed = changed if isinstance(changed, bool) else None
        if self.verification.get("expected_state_verified") is True:
            self.expected_state_verified = True
        if self.verification.get("user_objective_completed") is True:
            self.user_objective_completed = True
        if self.execution_status == ExecutionStatus.TASK_COMPLETED and self.verification.get("passed") is True:
            self.user_objective_completed = True
        # Non-terminal and partially-terminal statuses should not be overridden
        # by the verification check — they represent intentional stop states.
        _verification_override_statuses = {
            ExecutionStatus.STATE_VERIFIED,
            ExecutionStatus.TASK_COMPLETED,
        }
        if self.execution_status in _verification_override_statuses:
            evidence_present = (
                self.verification.get("verified") is True
                or self.verification.get("passed") is True
            )
            if not self.success or not evidence_present:
                self.success = False
                self.execution_status = ExecutionStatus.VERIFICATION_FAILED
                self.error = self.error or "Verification evidence is missing or unsuccessful."

    @classmethod
    def error_result(
        cls,
        error: str,
        output: str = "",
        **kwargs: Any
    ):
        return cls(
            success=False,
            output=output,
            error=error,
            **kwargs,
        )

    @classmethod
    def success_result(
        cls,
        output: str,
        **kwargs: Any
    ):
        return cls(
            success=True,
            output=output,
            error=None,
            **kwargs
        )
    
    def to_model_output(self) -> str:
        if self.success:
            return self.output

        if self.execution_status == ExecutionStatus.VERIFICATION_FAILED:
            return f"Verification failed after the action executed: {self.error}\n\n{self.output}"

        if self.execution_status in {
            ExecutionStatus.TASK_BLOCKED,
            ExecutionStatus.TASK_AWAITING_APPROVAL,
            ExecutionStatus.TASK_VERIFICATION_REQUIRED,
            ExecutionStatus.TASK_PARTIAL,
        }:
            return f"Task stopped ({self.execution_status.value}): {self.error or self.output}\n\n{self.output}"

        return f"Error: {self.error}\n\nOutput:\n{self.output}"


@dataclass
class ToolConfirmation:
    tool_name: str
    params: dict[str, Any]
    description: str
    diff: FileDiff | None = None
    affected_paths: list[Path] = field(default_factory=list)
    command: str | None = None
    is_dangerous: bool = False
    risk_level: str = "medium"
    shell_type: str = "unknown"

@dataclass
class ToolInvocation:
    params: dict[str, Any]
    cwd: Path
    call_id: str | None = None
    # Parent session's confirmation callback, so tools that spawn nested
    # agents (subagents) keep routing approvals through the user.
    confirmation_callback: Callable[['ToolConfirmation'], Awaitable[bool]] | None = None
    progress_callback: Callable[[str], None] | None = None
    # Task-scoped backend authorization id for this invocation.
    task_id: str | None = None
    # Absolute paths outside the workspace that the backend approved for this
    # call (see ToolRegistry._authorize_outside_workspace).
    approved_outside_paths: set[Path] = field(default_factory=set)
    # Optional cooperative cancellation signal (set by a caller/registry).
    cancel_event: Any = None

    def is_cancelled(self) -> bool:
        event = self.cancel_event
        if event is None:
            return False
        try:
            if callable(getattr(event, "is_set", None)):
                return bool(event.is_set())
        except Exception:
            return False
        return False

    def report_progress(self, chunk: str) -> None:
        if self.progress_callback is None:
            return
        try:
            self.progress_callback(chunk)
        except Exception:
            pass

    def resolve_path(self, path: str | Path) -> Path:
        """Resolve `path` against this invocation's working directory.

        Managed global locations (user skills, KRYTH config, scratch) are
        always permitted. Any other out-of-workspace path is permitted only
        when the backend approved it for this invocation; otherwise
        ``PathOutsideWorkspaceError`` is raised and the registry turns it into
        an approval request or a clean error result.
        """
        from utils.paths import (
            PathOutsideWorkspaceError,
            is_managed_global_path,
            resolve_path as _resolve_path,
            resolve_unrestricted_path,
        )

        try:
            return _resolve_path(self.cwd, path)
        except PathOutsideWorkspaceError:
            resolved = resolve_unrestricted_path(self.cwd, path)
            if is_managed_global_path(resolved):
                return resolved
            if resolved in self.approved_outside_paths:
                return resolved
            raise

class Tool(abc.ABC):
    name: str = "base_tool"
    description: str = "Base tool"
    kind: ToolKind = ToolKind.READ

    def __init__(self, config: Config) -> None:
        self.config = config

    @property
    def schema(self) -> dict[str, Any] | type['BaseModel']:
        raise NotImplementedError("Error: Tool must defined a schema property or an attribute.")

    @abc.abstractmethod
    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        pass

    def validate_params(self, params: dict[str, Any]) -> list[str]:
        schema = self.schema
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            try:
                schema(**params)
            except ValidationError as e:
                errors = []
                for error in e.errors():
                    loc = ".".join(str(x) for x in error.get("loc", []))
                    msg = error.get('msg', 'Validation Error')
                    errors.append(f"Parameter '{loc}': {msg}")

                return errors
            except Exception as e:
                return [str(e)]

        elif isinstance(schema, dict):
            if not isinstance(params, dict):
                return ["Parameters must be a JSON object."]
            try:
                import jsonschema
                validator_cls = jsonschema.validators.validator_for(schema)
                validator_cls.check_schema(schema)
                validator = validator_cls(schema)
                errors = []
                for err in sorted(validator.iter_errors(params), key=lambda e: list(e.path)):
                    loc = ".".join(str(x) for x in err.path)
                    if loc:
                        errors.append(f"Parameter '{loc}': {err.message}")
                    else:
                        errors.append(err.message)
                return errors
            except Exception as e:
                return [f"Schema validation error: {e}"]

        return []

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return self.kind in {
            ToolKind.WRITE,
            ToolKind.BASH,
            ToolKind.NETWORK,
            ToolKind.MEMORY,
            ToolKind.MCP,
        }

    def execution_timeout(self, params: dict[str, Any]) -> float | None:
        """Optional tool-specific outer execution deadline in seconds.

        The registry uses this when a tool's real runtime can legitimately
        exceed the generic read/default deadline (for example browser capture,
        wait_for, or MCP calls with their own inner timeout).
        """
        return None

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation | None:
        if not self.is_mutating(invocation.params):
            return None

        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Run {self.name}",
            affected_paths=self.affected_paths(invocation),
        )

    def affected_paths(self, invocation: ToolInvocation) -> list[Path]:
        path = invocation.params.get("path")
        if not isinstance(path, str) or not path:
            return []

        # Resolve without the workspace boundary: an out-of-workspace target
        # has to reach the approval layer as a concrete path, not as an
        # exception, so the user can be asked about it.
        from utils.paths import resolve_unrestricted_path

        try:
            return [resolve_unrestricted_path(invocation.cwd, path)]
        except (OSError, ValueError):
            return []

    def target_paths(self, invocation: ToolInvocation) -> list[Path]:
        """Absolute filesystem paths this call is about to touch.

        The registry uses this to detect a workspace-boundary crossing before
        the tool runs, so the crossing can be routed through the ApprovalManager
        instead of failing outright.
        """
        return self.affected_paths(invocation)

    @staticmethod
    def _inline_json_schema_refs(node: Any, defs: dict[str, Any], seen: frozenset[str] = frozenset()) -> Any:
        """Recursively resolve local `#/$defs/...` references for provider compatibility."""
        if isinstance(node, list):
            return [Tool._inline_json_schema_refs(item, defs, seen) for item in node]
        if not isinstance(node, dict):
            return node

        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            def_name = ref.split("#/$defs/", 1)[1]
            if def_name in defs and def_name not in seen:
                resolved = Tool._inline_json_schema_refs(defs[def_name], defs, seen | {def_name})
                merged = dict(resolved) if isinstance(resolved, dict) else {}
                for k, v in node.items():
                    if k != "$ref":
                        merged[k] = Tool._inline_json_schema_refs(v, defs, seen)
                return merged

        return {
            k: Tool._inline_json_schema_refs(v, defs, seen)
            for k, v in node.items()
            if k != "$defs"
        }

    def to_openai_schema(self) -> dict[str, Any]:
        schema = self.schema

        if isinstance(schema, type) and issubclass(schema, BaseModel):
            json_schema = model_json_schema(schema, mode='serialization')
            defs = json_schema.get('$defs') or {}
            properties = self._inline_json_schema_refs(json_schema.get('properties', {}), defs)

            return {
                'name': self.name,
                'description': self.description,
                'parameters': {
                    'type': 'object',
                    'properties': properties,
                    'required': json_schema.get('required', [])
                }
            }
        if isinstance(schema, dict):
            result = {
                'name': self.name,
                'description': self.description,
            }

            if 'parameters' in schema:
                result['parameters'] = schema["parameters"]
            else:
                result["parameters"] = schema # type: ignore

            return result

        raise ValueError(f"Error: Invalid schema type for tool: {self.name}: {type(schema)}")
