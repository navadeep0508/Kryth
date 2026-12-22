import asyncio
import time
import uuid
import subprocess
from enum import Enum
from pathlib import Path
from typing import Any


class WorkerLifecycleState(str, Enum):
    """Observable lifecycle states for a subagent worker."""

    CREATED = "CREATED"
    INITIALIZING = "INITIALIZING"
    READY = "READY"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"

from pydantic import BaseModel, Field

from config import Config
from dataclasses import dataclass
from tools import Tool, ToolInvocation
from tools.base import ToolConfirmation, ToolResult, ToolKind

class SubagentParams(BaseModel):
    goal: str = Field(
        ...,
        description='The specific task or goal for the subagent to accomplish or achieve.'
    )

@dataclass
class SubagentDefinition:
    name: str
    description: str
    goal_prompt: str
    allowed_tools: list[str] | None = None
    max_turns: int = 20
    timeout_seconds: float = 600

class SubAgentTool(Tool):
    def __init__(self, config: Config, definition: SubagentDefinition):
        super().__init__(config)

        self.definition = definition
    
    @property
    def name(self) -> str:
        return f"subagent_{self.definition.name}"

    @property
    def description(self) -> str:
        return self.definition.description

    schema = SubagentParams
    kind = ToolKind.SUBAGENT

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return True

    def subagent_config(self) -> Config:
        """The parent config, narrowed to what this sub-agent may do."""

        config_dict = self.config.to_dict()
        config_dict['max_turns'] = self.definition.max_turns
        if self.definition.allowed_tools:
            config_dict['allowed_tools'] = self.definition.allowed_tools

        # A sub-agent run belongs to the turn that spawned it, not in the
        # user's session list, so it is never checkpointed.
        config_dict['session'] = {'enabled': False}

        return Config(**config_dict)

    async def execute(self, invocation: ToolInvocation) -> ToolResult:

        from agent.agent import Agent
        from agent.events import AgentEventType
        
        params = SubagentParams(**invocation.params)

        if not params.goal:
            return ToolResult.error_result(
                'No goal or task was specified for a subagent'
            )
        
        subagent_config = self.subagent_config()

        prompt = f"""

        You are a specialized sub-agent with a specific task to complete.

        The prompt is: {self.definition.goal_prompt}

        Your Task/Goal is TO: 
        {params.goal}

        IMPORTANT CRITERIA:
        - Focus only on completing that specific task, don't wander or astray from it.
        - Do not engage in unrelated actions that are not pertinent to the task.
        - Once you have completed the task, goal, or have an answer for the user, display and provide your final response to the user.
        - Be concise and direct in your output.

        """

        tool_calls = []
        final_response = None
        error = None
        terminate_response = 'goal'
        lifecycle_state = WorkerLifecycleState.CREATED
        lifecycle_history = [lifecycle_state.value]
        started_mono = time.monotonic()

        def _transition(state: WorkerLifecycleState) -> None:
            nonlocal lifecycle_state
            lifecycle_state = state
            lifecycle_history.append(state.value)

        # Route the subagent's approvals through the parent session's
        # confirmation callback so nested tool calls cannot bypass the
        # approval flow. The description is prefixed so the user can see
        # which subagent is asking.
        parent_callback = invocation.confirmation_callback
        subagent_callback = None
        if parent_callback is not None:
            subagent_name = self.definition.name

            async def subagent_callback(confirmation: ToolConfirmation) -> bool:
                confirmation.description = (
                    f"[subagent: {subagent_name}] {confirmation.description}"
                )
                return await parent_callback(confirmation)

        try:
            subagent_name = self.definition.name
            _transition(WorkerLifecycleState.INITIALIZING)

            def report_subagent_progress(chunk: str) -> None:
                lines = chunk.splitlines() or [chunk]
                for line in lines:
                    if line.strip():
                        invocation.report_progress(f"{subagent_name} › {line}")

            async with Agent(
                subagent_config,
                confirmation_callback=subagent_callback,
                is_subagent=True,
            ) as agent:
                agent.progress_callback = report_subagent_progress
                _transition(WorkerLifecycleState.READY)
                if invocation.is_cancelled():
                    terminate_response = 'cancelled'
                    error = 'Sub-agent cancelled before start'
                    final_response = error
                    _transition(WorkerLifecycleState.CANCELLED)
                else:
                    _transition(WorkerLifecycleState.RUNNING)
                    invocation.report_progress(f"{subagent_name} › starting")
                    deadline = asyncio.get_running_loop().time() + self.definition.timeout_seconds
                    async for event in agent.run(prompt):
                        if invocation.is_cancelled():
                            terminate_response = 'cancelled'
                            error = 'Sub-agent cancelled'
                            final_response = error
                            _transition(WorkerLifecycleState.CANCELLED)
                            invocation.report_progress(f"{subagent_name} › cancelled")
                            break
                        if asyncio.get_running_loop().time() > deadline:
                            terminate_response = 'timeout'
                            error = f'Sub-agent timed out after {self.definition.timeout_seconds:g}s'
                            final_response = error
                            _transition(WorkerLifecycleState.TIMEOUT)
                            invocation.report_progress(f"{subagent_name} › timed out")
                            break

                        if event.type == AgentEventType.TOOL_CALL_START:
                            tool_name = event.data.get('name', 'unknown')
                            tool_calls.append(tool_name)
                            invocation.report_progress(f"{subagent_name} › running {tool_name}")
                        elif event.type == AgentEventType.TOOL_CALL_COMPLETE:
                            tool_name = event.data.get('name', 'unknown')
                            status = "completed" if event.data.get("success") else "failed"
                            invocation.report_progress(
                                f"{subagent_name} › {status} {tool_name}"
                            )
                        elif event.type == AgentEventType.TEXT_COMPLETE:
                            final_response = event.data.get('content')
                        elif event.type == AgentEventType.AGENT_END:
                            if final_response is None:
                                final_response = event.data.get('response')
                        elif event.type == AgentEventType.AGENT_ERROR:
                            terminate_response = 'error'
                            error = event.data.get('error', 'Unknown')
                            final_response = f"Sub-agent error: {error}"
                            _transition(WorkerLifecycleState.FAILED)
                            invocation.report_progress(f"{subagent_name} › failed")
                            break
                    if lifecycle_state == WorkerLifecycleState.RUNNING:
                        _transition(WorkerLifecycleState.COMPLETED)
        except asyncio.CancelledError:
            terminate_response = 'cancelled'
            error = 'Sub-agent cancelled'
            final_response = error
            _transition(WorkerLifecycleState.CANCELLED)
            invocation.report_progress(f"{self.definition.name} › cancelled")
        except Exception as e:
            terminate_response = 'error'
            error = str(e)
            final_response = f"Sub-agent failed: {e}"
            _transition(WorkerLifecycleState.FAILED)
            invocation.report_progress(f"{self.definition.name} › failed")

        duration_ms = int(round((time.monotonic() - started_mono) * 1000))
        result = f"""Sub-agent '{self.definition.name}' finished ({lifecycle_state.value}).

        Termination: {terminate_response}
        Tools called: {', '.join(tool_calls) if tool_calls else 'None'}

        Result: 
        {final_response or 'No response'}

        """
        metadata = {
            "subagent": self.definition.name,
            "lifecycle_state": lifecycle_state.value,
            "lifecycle_history": lifecycle_history,
            "termination": terminate_response,
            "tools_called": tool_calls,
            "duration_ms": duration_ms,
        }

        if error or lifecycle_state in {
            WorkerLifecycleState.FAILED,
            WorkerLifecycleState.CANCELLED,
            WorkerLifecycleState.TIMEOUT,
        }:
            if lifecycle_state == WorkerLifecycleState.TIMEOUT:
                metadata["timed_out"] = True
                metadata["error_category"] = "TIMEOUT"
            return ToolResult.error_result(
                error or result,
                output=result,
                metadata=metadata,
            )

        return ToolResult.success_result(
            result,
            metadata=metadata,
        )

CODEBASE_INVESTIGATOR = SubagentDefinition(

    name='codebase_investigator',
    description='Investigates the codebase to answer question about code structure, or is a pre-req for code review.',
    goal_prompt="""

    You are a codebase investigation specialist. Your job is soley to explore and understand code to answer questions.
    Use tools that can only read files, ex: read, grep, glob, and list_directories to investigation.
    I repeat, DO NOT modify any files.

    """,

    allowed_tools=[
        "read",
        "grep",
        "glob",
        "list_directories"
    ],

    max_turns=15
)

CODE_REVIEWER = SubagentDefinition(

    name = 'code_reviewer',
    description='Reviews code changes and provides feedback on quality, bugs and improvements upon the request of the user',
    goal_prompt="""

    You are a code review specialist. Your job is to review code and provide constructive feedback to the user. 
    Look for bugs, inconsistent or non-clean code, security vulnerabilities or issues, and improvement opportunities.
    Use read, list_directories and grep to examine the code.

    """,

    allowed_tools=[
        "read",
        "grep",
        "list_directories"
    ],

    max_turns=10,
    timeout_seconds=300

)

SOFTWARE_ARCHITECT = SubagentDefinition(

    name = 'software_architect',
    description="Changes code based on the user's prompt, provides clean and quality code and does not stray away from the codestyle written by the developer of the project.",

    goal_prompt="""

    You are a software architect. Your job is to maintain quality code in the codebase and write functional code. 
    Read before you write, implement code based on user's request.
    Especially, use the plan tool when tasks get complicated or long.
    You can give back feedback of code if necessary Tools that can be called and used are
    read, list_directories, grep, glob, write, edit, apply_patch, plan

    """,

    allowed_tools=[
        'read',
        'list_directories',
        'grep',
        'glob',
        'write',
        'edit',
        'apply_patch',
        'plan'
    ],

    max_turns=10
)

TEST_WRITER = SubagentDefinition(

    name = 'test_writer',
    description="Creates tests upon the user's request to make tests for their code. Make sure to test for edge cases and specific ways the code can error.",

    goal_prompt=""""

    You are a code test writer, your speciality is in writing tests for the user to put their code against edge cases, and special areas where their code
    can fail.

    Especially, use tools like plan to plan out multiple tests if neccessary, tools you can call are read, list_directories, grep, glob, write, edit, apply_patch, bash, and plan.

    """,

    allowed_tools=[
        'read',
        'list_directories',
        'grep',
        'glob',
        'write',
        'plan',
        'edit',
        'apply_patch',
        'bash'
    ],

    max_turns=10
)

DEBUGGER = SubagentDefinition(

    name = "debugger",
    description="You are a debugger, you help find errors or incosistencies in code then use tools like read, write, and edit to fix files.",
    goal_prompt="""

    You are a professional debugger. Your purpose in working with the user is to find bugs of any severity in the code.
    Use the plan tool when debugging gets complex or long.
    Use tools such as: grep, glob, write, edit, apply_patch, read, plan

    """,

    allowed_tools=[
        'grep',
        'glob',
        'write',
        'edit',
        'apply_patch',
        'read',
        'plan'
    ],

    max_turns=10

)

# Will add more subagent definitions

def get_default_subagent_definitions() -> list[SubagentDefinition]:
    return [
        CODEBASE_INVESTIGATOR,
        CODE_REVIEWER,
        SOFTWARE_ARCHITECT,
        TEST_WRITER,
        DEBUGGER,
    ]


class ParallelSubagentTask(BaseModel):
    name: str = Field(..., description="Short unique subagent task name.")
    goal: str = Field(..., description="Specific task for the subagent.")
    subagent: str = Field(
        "codebase_investigator",
        description="Subagent definition name.",
    )
    allowed_files: list[str] = Field(
        default_factory=list,
        description="Optional files this task may edit.",
    )
    scope: list[str] = Field(
        default_factory=list,
        description="Optional directories or files this task should focus on (keeps scans bounded).",
    )
    timeout_seconds: float = Field(
        300.0,
        ge=1.0,
        le=1800.0,
    )


class ParallelSubagentParams(BaseModel):
    tasks: list[ParallelSubagentTask] = Field(..., min_length=1, max_length=8)
    max_parallel: int = Field(2, ge=1, le=4)
    use_worktrees: bool = Field(False)


class ParallelSubagentTool(Tool):
    name = "parallel_subagents"
    description = "Run independent subagent tasks concurrently with bounded concurrency and file-overlap protection."
    kind = ToolKind.SUBAGENT
    schema = ParallelSubagentParams

    def __init__(self, config: Config):
        super().__init__(config)
        self._definitions = {
            definition.name: definition
            for definition in get_default_subagent_definitions()
        }

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return True

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = ParallelSubagentParams(**invocation.params)
        tasks = params.tasks

        owners: dict[str, str] = {}
        conflicts: list[str] = []
        for task in tasks:
            for raw_path in task.allowed_files:
                normalized = str(Path(raw_path).as_posix()).lstrip("./")
                owner = owners.get(normalized)
                if owner and owner != task.name:
                    conflicts.append(f"{owner} and {task.name}: {normalized}")
                owners[normalized] = task.name

        if conflicts:
            return ToolResult.error_result(
                "Parallel subagents refused overlapping file ownership:\n" + "\n".join(conflicts),
                metadata={
                    "status": "blocked",
                    "conflicts": conflicts,
                    "task_count": len(tasks),
                },
            )

        semaphore = asyncio.Semaphore(params.max_parallel)

        async def run_task(task: ParallelSubagentTask) -> dict[str, Any]:
            async with semaphore:
                definition = self._definitions.get(task.subagent)
                if definition is None:
                    return {
                        "name": task.name,
                        "task_id": uuid.uuid4().hex,
                        "status": "failed",
                        "error": f"Unknown subagent definition: {task.subagent}",
                        "changed_files": [],
                        "result": "",
                    }

                definition = SubagentDefinition(
                    name=definition.name,
                    description=definition.description,
                    goal_prompt=definition.goal_prompt,
                    allowed_tools=definition.allowed_tools,
                    max_turns=definition.max_turns,
                    timeout_seconds=min(definition.timeout_seconds, task.timeout_seconds),
                )

                sub_config = self.config
                worktree_path: Path | None = None
                if params.use_worktrees:
                    try:
                        from tools.subagents.worktree import WorktreeManager

                        worktree_name = f"{task.name}-{uuid.uuid4().hex[:8]}"
                        worktree = WorktreeManager(invocation.cwd).create(worktree_name)
                        if worktree is not None:
                            worktree_path = worktree
                            config_dict = self.config.to_dict()
                            config_dict["cwd"] = str(worktree)
                            sub_config = Config(**config_dict)
                    except Exception:
                        worktree_path = None

                tool = SubAgentTool(sub_config, definition)
                scoped_goal = task.goal
                if task.scope:
                    scoped_goal = (
                        f"{task.goal}\n\nFocus only within this scope (do not scan the whole repository): "
                        + ", ".join(task.scope)
                    )
                if task.allowed_files:
                    scoped_goal = (
                        f"{scoped_goal}\n\nFiles this task may edit: "
                        + ", ".join(task.allowed_files)
                    )
                task_invocation = ToolInvocation(
                    params={"goal": scoped_goal},
                    cwd=sub_config.cwd,
                    call_id=uuid.uuid4().hex,
                    confirmation_callback=invocation.confirmation_callback,
                    progress_callback=invocation.progress_callback,
                    task_id=invocation.task_id,
                )
                try:
                    # Hard per-task deadline: the inner agent loop only checks
                    # its timeout between streamed events, so a stuck model or
                    # tool call could ignore it. wait_for cancels just this task
                    # and keeps sibling tasks isolated.
                    try:
                        result = await asyncio.wait_for(
                            tool.execute(task_invocation),
                            timeout=float(task.timeout_seconds) + 1.0,
                        )
                    except asyncio.TimeoutError:
                        return {
                            "name": task.name,
                            "task_id": task_invocation.call_id,
                            "status": "timed_out",
                            "error": f"Task timed out after {task.timeout_seconds:g}s.",
                            "changed_files": [],
                            "result": "",
                            "scope": task.scope,
                            "allowed_files": task.allowed_files,
                            "timeout_seconds": task.timeout_seconds,
                        }
                    status = "completed" if result.success else "failed"
                    if "Termination: timeout" in (result.output or ""):
                        status = "timed_out"
                    changed_files: list[str] = []
                    if worktree_path is not None:
                        proc = subprocess.run(
                            ["git", "-C", str(worktree_path), "diff", "--name-only"],
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            check=False,
                        )
                        if proc.returncode == 0:
                            changed_files = [
                                line.strip()
                                for line in proc.stdout.splitlines()
                                if line.strip()
                            ]
                    return {
                        "name": task.name,
                        "task_id": task_invocation.call_id,
                        "status": status,
                        "changed_files": changed_files,
                        "worktree": str(worktree_path) if worktree_path else None,
                        "result": result.output,
                        "error": result.error,
                    }
                except asyncio.CancelledError:
                    return {
                        "name": task.name,
                        "task_id": task_invocation.call_id,
                        "status": "cancelled",
                        "changed_files": [],
                        "worktree": str(worktree_path) if worktree_path else None,
                        "result": "",
                        "error": "Subagent cancelled.",
                    }

        outcomes = await asyncio.gather(*(run_task(task) for task in tasks))
        completed = sum(1 for item in outcomes if item["status"] == "completed")
        failed = sum(1 for item in outcomes if item["status"] == "failed")
        cancelled = sum(1 for item in outcomes if item["status"] == "cancelled")
        timed_out = sum(1 for item in outcomes if item["status"] == "timed_out")
        output_lines = [
            f"{len(outcomes)} subagents: {completed} completed, {failed} failed, "
            f"{timed_out} timed out, {cancelled} cancelled."
        ]
        for item in outcomes:
            output_lines.append(
                f"\n[{item['status']}] {item['name']} ({item['task_id']})"
                + (f"\nChanged files: {', '.join(item['changed_files'])}" if item["changed_files"] else "")
                + f"\n{item['result'] or item['error'] or 'No result'}"
            )

        output_text = "\n".join(output_lines)
        all_succeeded = failed == 0 and cancelled == 0 and timed_out == 0
        any_succeeded = completed > 0
        metadata = {
            "status": "completed" if all_succeeded else ("partial" if any_succeeded else "failed"),
            "task_count": len(outcomes),
            "completed": completed,
            "failed": failed,
            "timed_out": timed_out,
            "cancelled": cancelled,
            "outcomes": outcomes,
        }
        if not any_succeeded:
            return ToolResult.error_result(
                f"All {len(outcomes)} parallel subagent task(s) failed, timed out, or were cancelled.",
                output=output_text,
                metadata=metadata,
            )
        return ToolResult.success_result(
            output_text,
            metadata=metadata,
            execution_status=None,
        )