"""Persistent failure-learning store for KRYTH execution.

Every failed tool or agent operation is recorded with its category, root
cause, occurrence count, corrective action, verification result, and a
regression-test requirement. Future identical operations are flagged so the
agent does not blindly repeat the same failure. Records are redacted and
stored inside the active workspace under ``.kryth/failure_learning.json``.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.core.error_recovery import ErrorRecoveryEngine
from utils.execution_record import _safe

_MAX_LESSONS = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def operation_fingerprint(tool_name: str, params: dict[str, Any] | None) -> str:
    """Stable fingerprint of a tool call's identity and arguments."""
    safe_params = _safe(params or {})
    try:
        canonical = json.dumps(
            safe_params, sort_keys=True, default=str, separators=(",", ":")
        )
    except (TypeError, ValueError):
        canonical = repr(safe_params)
    return hashlib.sha256(
        f"{tool_name}:{canonical}".encode("utf-8", errors="replace")
    ).hexdigest()[:20]


@dataclass
class FailureLesson:
    lesson_id: str
    timestamp: str
    last_seen_at: str
    workspace: str
    task_id: str | None
    tool_name: str
    operation_key: str
    failure_category: str
    root_cause: str
    failed_operation: dict[str, Any]
    corrective_action: str
    verification_result: str = "pending"
    regression_test: str = "pending: add a regression test reproducing this failure"
    resolved: bool = False
    occurrence_count: int = 1


class FailureLearningStore:
    """Workspace-scoped persistent failure lessons."""

    def __init__(self, workspace: Path | str) -> None:
        self.workspace = Path(workspace).resolve()
        self.path = self.workspace / ".kryth" / "failure_learning.json"
        self._lessons: list[FailureLesson] | None = None
        self._engine = ErrorRecoveryEngine()

    # -- persistence -------------------------------------------------------

    def _load(self) -> list[FailureLesson]:
        if self._lessons is not None:
            return self._lessons
        lessons: list[FailureLesson] = []
        try:
            if self.path.is_file():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                items = raw.get("lessons", []) if isinstance(raw, dict) else []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    try:
                        lessons.append(FailureLesson(**item))
                    except TypeError:
                        continue
        except (OSError, ValueError):
            lessons = []
        self._lessons = lessons[-_MAX_LESSONS:]
        return self._lessons

    def _save(self) -> None:
        assert self._lessons is not None
        self._lessons = self._lessons[-_MAX_LESSONS:]
        payload = {
            "schema_version": 1,
            "updated_at": _now(),
            "lessons": [asdict(item) for item in self._lessons],
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_path = tempfile.mkstemp(
                prefix="failure_learning_", suffix=".tmp", dir=str(self.path.parent)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, self.path)
            finally:
                try:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
                except OSError:
                    pass
        except OSError:
            # Learning must never break execution; keep the in-memory lesson.
            pass

    # -- learning API ------------------------------------------------------

    def _corrective_action(self, error_text: str, category_value: str) -> str:
        try:
            from tools.core.error_recovery import ErrorCategory

            try:
                category = ErrorCategory(category_value)
            except ValueError:
                category = self._engine.classify(error_text).category
            plan = self._engine.recovery_plan(category, error_text)
            if plan.primary_action:
                return plan.primary_action
        except Exception:
            pass
        return "Inspect the error, fix the root cause, and verify the result before retrying."

    def lookup(
        self, tool_name: str, params: dict[str, Any] | None
    ) -> FailureLesson | None:
        """Return the newest unresolved lesson for this exact operation."""
        key = operation_fingerprint(tool_name, params or {})
        for lesson in reversed(self._load()):
            if lesson.operation_key == key and not lesson.resolved:
                return lesson
        return None

    def record_failure(
        self,
        tool_name: str,
        params: dict[str, Any] | None,
        error: Exception | str,
        *,
        task_id: str | None = None,
        error_category: str | None = None,
        root_cause: str | None = None,
        corrective_action: str | None = None,
        verification_result: str = "pending",
        regression_test: str | None = None,
    ) -> FailureLesson:
        error_text = str(error)
        classification = self._engine.classify(error_text)
        category = (
            str(error_category).strip()
            if isinstance(error_category, str) and error_category.strip()
            else classification.category.value
        )
        key = operation_fingerprint(tool_name, params or {})
        operation = {
            "tool_name": tool_name,
            "params": _safe(params or {}),
            "error": _safe(error_text)[:1000],
        }
        lessons = self._load()
        now = _now()
        for lesson in reversed(lessons):
            if lesson.operation_key == key and not lesson.resolved:
                lesson.occurrence_count += 1
                lesson.last_seen_at = now
                lesson.task_id = task_id or lesson.task_id
                lesson.root_cause = root_cause or lesson.root_cause
                lesson.corrective_action = corrective_action or lesson.corrective_action
                lesson.verification_result = verification_result
                lesson.failed_operation = operation
                self._save()
                return lesson

        lesson = FailureLesson(
            lesson_id=uuid.uuid4().hex[:12],
            timestamp=now,
            last_seen_at=now,
            workspace=str(self.workspace),
            task_id=task_id,
            tool_name=tool_name,
            operation_key=key,
            failure_category=category,
            root_cause=root_cause
            or (classification.message.splitlines()[0][:500] if classification.message else category),
            failed_operation=operation,
            corrective_action=corrective_action
            or self._corrective_action(error_text, category),
            verification_result=verification_result,
            regression_test=regression_test
            or f"pending: add a regression test reproducing this {tool_name} failure",
            resolved=False,
            occurrence_count=1,
        )
        lessons.append(lesson)
        self._save()
        return lesson

    def record_correction(
        self,
        tool_name: str,
        params: dict[str, Any] | None,
        *,
        verification_result: str = "verified: operation succeeded",
        regression_test: str | None = None,
    ) -> FailureLesson | None:
        """Mark the newest unresolved lesson for this operation as corrected."""
        lesson = self.lookup(tool_name, params)
        if lesson is None:
            return None
        lesson.resolved = True
        lesson.verification_result = verification_result
        lesson.last_seen_at = _now()
        if regression_test:
            lesson.regression_test = regression_test
        self._save()
        return lesson

    def recent(self, limit: int = 20) -> list[FailureLesson]:
        return list(reversed(self._load()[-limit:]))

    def format_hint(self, lesson: FailureLesson) -> str:
        return (
            f"Identical operation failed {lesson.occurrence_count} time(s) "
            f"({lesson.failure_category}). Corrective action: {lesson.corrective_action}"
        )


__all__ = [
    "FailureLesson",
    "FailureLearningStore",
    "operation_fingerprint",
]
