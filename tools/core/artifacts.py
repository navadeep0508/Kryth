"""First-class Markdown artifact tools and planning review gate for KRYTH."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from config.config import Config, ExecutionMode
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult

ArtifactType = Literal["task", "implementation_plan", "walkthrough"]

ARTIFACT_FILENAMES: dict[str, str] = {
    "task": "task.md",
    "implementation_plan": "implementation_plan.md",
    "walkthrough": "walkthrough.md",
}

ARTIFACT_TITLES: dict[str, str] = {
    "task": "Task Checklist",
    "implementation_plan": "Implementation Plan",
    "walkthrough": "Walkthrough",
}

_CHECKBOX_RE = re.compile(r"^(?P<indent>\s*)[-*]\s+\[(?P<mark>[ /xX-])\]\s+(?P<label>.+?)\s*$")


def _normalize_task_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip().lower())


def parse_task_checklist(
    markdown: str,
) -> tuple[list[dict[str, Any]], str | None, str | None]:
    """Parse `- [ ]` / `- [/]` / `- [x]` checklist items from ``task.md`` Markdown.

    Returns ``(items, active_task_id, active_task_label)`` where each item has a
    deterministic ``id`` derived from its normalized label so tool traces stay attached
    to the same checklist step as its marker transitions ``[ ] -> [/] -> [x]``.
    """
    items: list[dict[str, Any]] = []
    seen_hashes: dict[str, int] = {}
    active_task_id: str | None = None
    active_task_label: str | None = None

    for line_no, raw_line in enumerate(markdown.splitlines(), start=1):
        match = _CHECKBOX_RE.match(raw_line)
        if not match:
            continue
        mark = match.group("mark")
        label = match.group("label").strip()
        indent = len(match.group("indent"))
        if mark == "/":
            status = "in_progress"
        elif mark in {"x", "X"}:
            status = "completed"
        elif mark == "-":
            status = "cancelled"
        else:
            status = "pending"

        norm = _normalize_task_label(label)
        digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]
        count = seen_hashes.get(digest, 0) + 1
        seen_hashes[digest] = count
        task_id = f"task-{digest}" if count == 1 else f"task-{digest}-{count}"

        item = {
            "id": task_id,
            "label": label,
            "content": label,
            "status": status,
            "level": indent // 2,
            "line": line_no,
        }
        items.append(item)
        if status == "in_progress":
            active_task_id = task_id
            active_task_label = label

    return items, active_task_id, active_task_label


def artifact_disk_path(cwd: Path, session_id: str, artifact_type: str) -> Path:
    """Return the canonical ``.kryth/artifacts/<session_id>/<file>.md`` path."""
    filename = ARTIFACT_FILENAMES.get(artifact_type, f"{artifact_type}.md")
    safe_session = re.sub(r"[^A-Za-z0-9._-]", "_", session_id or "default")
    return Path(cwd) / ".kryth" / "artifacts" / safe_session / filename


def parse_walkthrough_metadata(markdown: str) -> dict[str, Any]:
    """Extract lightweight structural signals (verification badge, file refs) from walkthrough.md."""
    lower = markdown.lower()
    tests_failed = bool(
        re.search(r"\b\d+\s+failed\b", lower)
        or "verification failed" in lower
        or "tests failed" in lower
    )
    tests_passed = (not tests_failed) and bool(
        re.search(r"\b\d+\s+passed\b", lower)
        or "all checks passed" in lower
        or "tests passed" in lower
        or "verified" in lower
    )
    return {
        "has_verification": tests_passed or tests_failed,
        "tests_passed": None if not (tests_passed or tests_failed) else tests_passed,
    }


class UpdateArtifactParams(BaseModel):
    artifact_type: ArtifactType = Field(
        ...,
        description=(
            "Which first-class artifact to create or update: 'task' (task.md), "
            "'implementation_plan' (implementation_plan.md), or 'walkthrough' (walkthrough.md)."
        ),
    )
    content: str | None = Field(
        None,
        description="Full Markdown content to persist to `.kryth/artifacts/<session_id>/<artifact>.md`.",
    )
    markdown_content: str | None = Field(
        None,
        description="Alias for `content`: full Markdown content to persist.",
    )
    title: str | None = Field(
        None,
        description="Optional short display title for the artifact card.",
    )
    summary: str | None = Field(
        None,
        description="Optional 1-sentence summary shown on the inline artifact card.",
    )


class UpdateArtifactTool(Tool):
    """Persist first-class Markdown artifacts (task.md, implementation_plan.md, walkthrough.md)."""

    name = "update_artifact"
    description = (
        "Create or update a first-class session Markdown artifact (`task`, `implementation_plan`, "
        "or `walkthrough`) stored under `.kryth/artifacts/<session_id>/`. Always mark the "
        "currently executing `task.md` item with `- [/]` before running tools under it, and `- [x]` "
        "once complete."
    )
    kind = ToolKind.MEMORY
    schema = UpdateArtifactParams

    def __init__(self, config: Config) -> None:
        super().__init__(config)
        self._session_id_provider: Callable[[], str] | None = None
        self._on_artifact_updated: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None

    def is_mutating(self, params: dict[str, Any]) -> bool:
        # Artifact files live exclusively under `.kryth/artifacts/<session_id>/` and must remain
        # writable during Planning mode before code mutations are approved.
        return False

    def set_session_hooks(
        self,
        session_id_provider: Callable[[], str],
        on_artifact_updated: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ) -> None:
        self._session_id_provider = session_id_provider
        self._on_artifact_updated = on_artifact_updated

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = UpdateArtifactParams(**invocation.params)
        raw_content = params.content if params.content is not None else params.markdown_content
        if raw_content is None:
            return ToolResult.error_result(
                "Either `content` or `markdown_content` must be provided for `update_artifact`."
            )
        content = raw_content.rstrip() + "\n"
        session_id = (
            self._session_id_provider()
            if self._session_id_provider is not None
            else str(getattr(self.config, "session_id", "") or "default")
        )
        target = artifact_disk_path(invocation.cwd, session_id, params.artifact_type)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

        rel_path = f".kryth/artifacts/{re.sub(r'[^A-Za-z0-9._-]', '_', session_id or 'default')}/{ARTIFACT_FILENAMES[params.artifact_type]}"
        title = (params.title or "").strip() or ARTIFACT_TITLES[params.artifact_type]
        summary = (params.summary or "").strip()

        metadata: dict[str, Any] = {
            "artifact_type": params.artifact_type,
            "filename": ARTIFACT_FILENAMES[params.artifact_type],
            "session_id": session_id,
            "title": title,
            "summary": summary,
            "file_path": str(target),
            "relative_path": rel_path,
            "content": content,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        if params.artifact_type == "task":
            items, active_task_id, active_task_label = parse_task_checklist(content)
            metadata["checklist"] = items
            metadata["active_task_id"] = active_task_id
            metadata["active_task_label"] = active_task_label
            completed = sum(1 for item in items if item["status"] == "completed")
            metadata["done_count"] = completed
            metadata["total_count"] = len(items)
            output = (
                f"Updated `{rel_path}` ({completed}/{len(items)} completed"
                + (f"; active: {active_task_label}" if active_task_label else "")
                + ")."
            )
        elif params.artifact_type == "walkthrough":
            wt_meta = parse_walkthrough_metadata(content)
            metadata.update(wt_meta)
            output = f"Updated `{rel_path}`."
        else:
            output = f"Updated `{rel_path}`."

        if self._on_artifact_updated is not None:
            res = self._on_artifact_updated(metadata)
            if res is not None and hasattr(res, "__await__"):
                await res

        return ToolResult.success_result(output=output, metadata=metadata)


class RequestPlanReviewParams(BaseModel):
    summary: str = Field(
        ...,
        description=(
            "Concise summary of the Implementation Plan, key file changes, and verification steps."
        ),
    )
    plan_path: str | None = Field(
        None,
        description="Optional relative path to `implementation_plan.md`.",
    )
    task_path: str | None = Field(
        None,
        description="Optional relative path to `task.md`.",
    )


class RequestPlanReviewTool(Tool):
    """Pause autonomous execution in Planning mode until the user clicks Proceed or submits comments."""

    name = "request_plan_review"
    description = (
        "In Planning mode, present `implementation_plan.md` to the user with inline Review and "
        "Proceed actions and pause until the user approves the plan or sends inline review comments. "
        "Skipped automatically in Turbo (Fast) mode."
    )
    kind = ToolKind.MEMORY
    schema = RequestPlanReviewParams

    def __init__(self, config: Config) -> None:
        super().__init__(config)
        self._requester: Callable[..., Awaitable[dict[str, Any]]] | None = None
        self._mode_provider: Callable[[], ExecutionMode] | None = None
        self._artifact_provider: Callable[[str], dict[str, Any] | None] | None = None
        self._session_id_provider: Callable[[], str] | None = None

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return False

    def set_session_hooks(
        self,
        *,
        requester: Callable[..., Awaitable[dict[str, Any]]],
        mode_provider: Callable[[], ExecutionMode],
        artifact_provider: Callable[[str], dict[str, Any] | None],
        session_id_provider: Callable[[], str],
    ) -> None:
        self._requester = requester
        self._mode_provider = mode_provider
        self._artifact_provider = artifact_provider
        self._session_id_provider = session_id_provider

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = RequestPlanReviewParams(**invocation.params)
        mode = (
            self._mode_provider()
            if self._mode_provider is not None
            else self.config.execution_mode
        )
        if mode != ExecutionMode.PLAN:
            return ToolResult.success_result(
                output="Turbo (Fast) mode active: plan review gate bypassed. Proceed directly with implementation.",
                metadata={"approved": True, "bypassed": True, "action": "fast_bypass"},
            )

        session_id = (
            self._session_id_provider()
            if self._session_id_provider is not None
            else str(getattr(self.config, "session_id", "") or "default")
        )
        plan_art = self._artifact_provider("implementation_plan") if self._artifact_provider else None
        task_art = self._artifact_provider("task") if self._artifact_provider else None

        plan_content = ""
        plan_rel_path = params.plan_path or ""
        if plan_art is not None:
            plan_content = str(plan_art.get("content") or "")
            plan_rel_path = plan_rel_path or str(plan_art.get("relative_path") or "")
        else:
            candidate = artifact_disk_path(invocation.cwd, session_id, "implementation_plan")
            if candidate.exists():
                plan_content = candidate.read_text(encoding="utf-8")
                plan_rel_path = plan_rel_path or f".kryth/artifacts/{re.sub(r'[^A-Za-z0-9._-]', '_', session_id or 'default')}/implementation_plan.md"

        if not plan_content.strip():
            return ToolResult.error_result(
                "Create `implementation_plan.md` with `update_artifact(artifact_type='implementation_plan', ...)` "
                "before calling `request_plan_review`."
            )

        task_rel_path = params.task_path or (
            str(task_art.get("relative_path") or "") if task_art else ""
        )

        if self._requester is None:
            return ToolResult.error_result(
                "Plan review gate cannot suspend because no UI session requester is attached."
            )

        response = await self._requester(
            summary=params.summary,
            plan_path=plan_rel_path,
            task_path=task_rel_path,
            plan_content=plan_content,
            call_id=invocation.call_id,
        )
        action = str(response.get("action") or "")
        approved = bool(response.get("approved", False))
        comments = response.get("comments") or []

        if approved:
            comment_note = ""
            if comments:
                formatted = "\n".join(
                    f"- Line {c.get('line', '?')}: {c.get('comment', '')}".strip()
                    for c in comments
                    if isinstance(c, dict)
                )
                if formatted:
                    comment_note = f"\n\nUser notes included with approval:\n{formatted}"
            return ToolResult.success_result(
                output=(
                    "Plan approved by user (`Proceed`). You may now execute implementation edits "
                    f"and commands according to `task.md`.{comment_note}"
                ),
                metadata={
                    "approved": True,
                    "action": action or "plan_approved",
                    "plan_path": plan_rel_path,
                    "comments": comments,
                },
            )

        if action == "plan_commented" or comments:
            formatted = "\n".join(
                f"- Line {c.get('line', '?')}: {c.get('comment', '')}"
                + (f" (`{c.get('quote', '')}`)" if isinstance(c, dict) and c.get("quote") else "")
                for c in comments
                if isinstance(c, dict)
            )
            return ToolResult.success_result(
                output=(
                    "User submitted review comments on the Implementation Plan (not yet approved):\n"
                    f"{formatted or response.get('feedback') or '(no details)'}\n\n"
                    "Update `task.md` and `implementation_plan.md` using `update_artifact`, then call "
                    "`request_plan_review` again. Do not modify codebase files yet."
                ),
                metadata={
                    "approved": False,
                    "action": "plan_commented",
                    "plan_path": plan_rel_path,
                    "comments": comments,
                },
            )

        return ToolResult.success_result(
            output="Plan review was cancelled or not approved. Stop here and await user input without modifying codebase files.",
            metadata={
                "approved": False,
                "action": action or "rejected",
                "plan_path": plan_rel_path,
                "comments": comments,
            },
        )
