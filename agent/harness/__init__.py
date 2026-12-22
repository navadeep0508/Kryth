"""Model-agnostic execution harness.

Everything here adapts the agent loop to the capability of the configured
model. No module in this package inspects a model name: tiers come from
configurable metadata and the declared context window.
"""

from agent.harness.capabilities import ModelCapabilities
from agent.harness.code_analysis import (
    OrphanFinding,
    StubFinding,
    extract_external_imports,
    find_missing_packages,
    find_orphaned_files,
    find_stub_markers,
    project_packages,
)
from agent.harness.environment import (
    ProjectEnvironment,
    detect_project_environment,
    ensure_project_environment,
    is_protected_file,
    protected_file_kind,
    render_project_environment_block,
)
from agent.harness.loop_guard import ActionLoopGuard, LoopVerdict, reflection_prompt
from agent.harness.session_state import (
    CODE_EXTENSIONS,
    FileSnapshot,
    WorkspaceSessionState,
    added_lines,
    clear_added_lines,
    created_files,
    file_snapshot,
    get_session_state,
    is_code_file,
    mark_file_created,
    mark_file_modified,
    mark_file_read,
    record_added_lines,
    record_file_snapshot,
    reset_session_state,
    was_file_read,
)
from agent.harness.tool_arguments import (
    PARSE_ERROR_KEY,
    ToolArgumentParse,
    parse_error_from,
    parse_tool_arguments,
)
from agent.harness.verification import (
    DomAuditFinding,
    PostWriteVerifier,
    TurnCompletionGate,
    VerificationOutcome,
    audit_dom_payload,
    build_dom_audit_script,
)

__all__ = [
    "CODE_EXTENSIONS",
    "ActionLoopGuard",
    "DomAuditFinding",
    "FileSnapshot",
    "LoopVerdict",
    "ModelCapabilities",
    "OrphanFinding",
    "PARSE_ERROR_KEY",
    "PostWriteVerifier",
    "ProjectEnvironment",
    "StubFinding",
    "ToolArgumentParse",
    "TurnCompletionGate",
    "VerificationOutcome",
    "WorkspaceSessionState",
    "added_lines",
    "audit_dom_payload",
    "build_dom_audit_script",
    "clear_added_lines",
    "created_files",
    "detect_project_environment",
    "ensure_project_environment",
    "extract_external_imports",
    "file_snapshot",
    "find_missing_packages",
    "find_orphaned_files",
    "find_stub_markers",
    "get_session_state",
    "is_code_file",
    "is_protected_file",
    "mark_file_created",
    "mark_file_modified",
    "mark_file_read",
    "parse_error_from",
    "parse_tool_arguments",
    "project_packages",
    "protected_file_kind",
    "record_added_lines",
    "record_file_snapshot",
    "reflection_prompt",
    "render_project_environment_block",
    "reset_session_state",
    "was_file_read",
]
