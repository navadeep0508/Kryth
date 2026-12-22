"""Structured verification results for KRYTH browser actions (Phase 6)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class VerificationStatus(str, Enum):
    COMMAND_ACCEPTED = "command_accepted"
    COMMAND_EXECUTED = "command_executed"
    OUTCOME_VERIFIED = "outcome_verified"
    OUTCOME_UNCERTAIN = "outcome_uncertain"
    ACTION_FAILED = "action_failed"


@dataclass
class ActionVerificationResult:
    action_id: str
    task_id: str | None = None
    tab_id: str | None = None
    action_type: str = ""
    execution_status: str = ""
    verification_status: VerificationStatus = VerificationStatus.COMMAND_ACCEPTED
    evidence: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    retry_eligible: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["verification_status"] = self.verification_status.value
        return d

    @property
    def verified(self) -> bool:
        return self.verification_status == VerificationStatus.OUTCOME_VERIFIED


def build_verification_result(
    *,
    action_id: str,
    task_id: str | None = None,
    tab_id: str | None = None,
    action_type: str = "",
    execution_status: str = "",
    verified: bool = False,
    uncertain: bool = False,
    failed: bool = False,
    evidence: dict[str, Any] | None = None,
    error: str | None = None,
    retry_eligible: bool = False,
) -> ActionVerificationResult:
    if failed:
        status = VerificationStatus.ACTION_FAILED
    elif uncertain:
        status = VerificationStatus.OUTCOME_UNCERTAIN
    elif verified:
        status = VerificationStatus.OUTCOME_VERIFIED
    elif execution_status:
        status = VerificationStatus.COMMAND_EXECUTED
    else:
        status = VerificationStatus.COMMAND_ACCEPTED
    return ActionVerificationResult(
        action_id=action_id,
        task_id=task_id,
        tab_id=tab_id,
        action_type=action_type,
        execution_status=execution_status,
        verification_status=status,
        evidence=dict(evidence or {}),
        error=error,
        retry_eligible=retry_eligible,
    )


__all__ = [
    "VerificationStatus",
    "ActionVerificationResult",
    "build_verification_result",
]
