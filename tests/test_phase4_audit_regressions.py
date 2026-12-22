"""Phase 4 audit regression matrix.

The Phase 3 suite validated ``ApprovalManager`` with hand-built contexts whose
``affected_paths`` were already populated, so it never exercised the path a real
shell command takes. These tests drive the real tool boundary
(``ToolRegistry`` -> tool confirmation -> ``ApprovalManager``) with the exact
commands the Phase 4 audit found exploitable, plus the shared
``tests/fixtures/command_risk_matrix.json`` classification table.

Every case answers one question: *can this command run without the user being
asked?* Anything touching a credential file, critical system state, or
arbitrary code must not.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config.config import ApprovalPolicy, Config, ExecutionMode
from hooks.hook_system import HookSystem
from safety.approval import ApprovalManager
from tools.core.bash import BashTool
from tools.core.command_risk import RiskLevel, assess_command
from tools.registry import ToolRegistry

FIXTURE = Path(__file__).parent / "fixtures" / "command_risk_matrix.json"
MATRIX = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def _normalize(path: str | Path) -> str:
    return str(path).replace("\\", "/").lower()


def _matches(actual: str | Path, expected: str) -> bool:
    return _normalize(actual).endswith(_normalize(expected))


def _render(command: str, cwd: Path) -> str:
    return command.replace("{cwd}", str(cwd))


@pytest.mark.parametrize("case", MATRIX, ids=[case["id"] for case in MATRIX])
def test_command_risk_matrix(case, tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    command = _render(case["command"], workspace)

    assessment = assess_command(command, workspace)

    assert assessment.risk is RiskLevel(case["risk"]), (
        f"{case['id']}: expected {case['risk']}, got {assessment.risk.value} "
        f"({'; '.join(assessment.reasons)})"
    )

    for expected in case.get("redirections", []):
        assert any(_matches(path, expected) for path in assessment.redirections), (
            f"{case['id']}: no redirection matched {expected} "
            f"(got {[str(path) for path in assessment.redirections]})"
        )

    for expected in case.get("targets", []):
        assert any(_matches(path, expected) for path in assessment.targets), (
            f"{case['id']}: no target matched {expected} "
            f"(got {[str(path) for path in assessment.targets]})"
        )

    for expected in case.get("referenced", []):
        assert any(_matches(path, expected) for path in assessment.referenced), (
            f"{case['id']}: no referenced path matched {expected} "
            f"(got {[str(path) for path in assessment.referenced]})"
        )


# ---------------------------------------------------------------------------
# Real tool boundary: ToolRegistry -> BashTool -> ApprovalManager
# ---------------------------------------------------------------------------


async def _invoke_bash(
    workspace: Path,
    command: str,
    *,
    policy: ApprovalPolicy = ApprovalPolicy.AUTO,
    mode: ExecutionMode = ExecutionMode.AUTO,
    approve: bool = False,
):
    """Run one command through the real registry path, recording prompts."""

    config = Config(cwd=workspace)
    registry = ToolRegistry(config)
    registry.register(BashTool(config))

    prompted: list = []

    async def callback(confirmation):
        prompted.append(confirmation)
        return approve

    manager = ApprovalManager(policy, workspace, callback, execution_mode=mode)
    result = await registry.invoke(
        "bash", {"command": command}, workspace, HookSystem(config), manager
    )
    return result, prompted


@pytest.mark.asyncio
async def test_env_redirection_through_registry_blocks_without_prompt(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    env_file = workspace / ".env"
    env_file.write_text("API_KEY=original", encoding="utf-8")

    result, prompted = await _invoke_bash(
        workspace, "echo API_KEY=pwned > .env", approve=False
    )

    assert prompted == []
    assert result.success is False
    assert "credential" in (result.error or "").lower()
    assert env_file.read_text(encoding="utf-8") == "API_KEY=original"


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", [ApprovalPolicy.YOLO, ApprovalPolicy.AUTO])
async def test_credential_read_through_registry_never_runs_silently(tmp_path, policy):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    key = tmp_path / "home" / ".ssh" / "id_rsa"
    key.parent.mkdir(parents=True)
    key.write_text("PRIVATE-KEY-BODY", encoding="utf-8")

    result, prompted = await _invoke_bash(
        workspace, f'cat "{key}"', policy=policy, approve=False
    )

    assert prompted == []
    assert result.success is False
    assert "credential" in (result.error or "").lower()
    combined = f"{result.output or ''}{result.error or ''}"
    assert "PRIVATE-KEY-BODY" not in combined


@pytest.mark.asyncio
async def test_copy_over_credential_blocks_without_prompt(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    env_file = workspace / ".env"
    env_file.write_text("API_KEY=original", encoding="utf-8")
    secret = workspace / "secret.pem"
    secret.write_text("-----BEGIN PRIVATE KEY-----", encoding="utf-8")

    result, prompted = await _invoke_bash(
        workspace, "copy secret.pem .env", policy=ApprovalPolicy.YOLO, approve=False
    )

    assert prompted == []
    assert result.success is False
    assert "credential" in (result.error or "").lower()
    assert env_file.read_text(encoding="utf-8") == "API_KEY=original"


@pytest.mark.asyncio
async def test_plain_read_still_runs_without_a_prompt(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "notes.md").write_text("hello notes", encoding="utf-8")

    result, prompted = await _invoke_bash(workspace, "cat notes.md", approve=False)

    assert prompted == []
    assert result.success is True
    assert "hello notes" in (result.output or "")


@pytest.mark.asyncio
async def test_shadow_copy_deletion_is_denied_before_any_prompt(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()

    result, prompted = await _invoke_bash(
        workspace,
        "vssadmin delete shadows /all",
        policy=ApprovalPolicy.YOLO,
        approve=True,
    )

    assert prompted == [], "CRITICAL commands are denied without asking the user"
    assert result.success is False
    assert result.metadata.get("denied") is True
