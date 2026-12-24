"""Regression tests for explicit workspace selection in KrythService._handle_set_cwd."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kryth.bridge.service import KrythService


@pytest.mark.asyncio
async def test_set_cwd_does_not_climb_to_parent_kryth_or_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Selecting a child folder inside a parent with .kryth/.git must keep the child folder."""
    projects_dir = tmp_path / "projects"
    (projects_dir / ".kryth").mkdir(parents=True)
    (projects_dir / ".git").mkdir(parents=True)
    child_dir = projects_dir / "openskydive"
    child_dir.mkdir()

    service = KrythService.__new__(KrythService)
    service._turn_task = None
    service._agent = None
    service._browser_engine = None
    service._browser_engine_cwd = None
    service.config = SimpleNamespace(
        cwd=projects_dir,
        execution_mode="default",
        approval="ask",
        model_name="test-model",
    )
    service.emit = AsyncMock()
    service._open_agent = AsyncMock()
    service._schedule_warmup_watch = MagicMock()
    service._build_state_snapshot = MagicMock(
        side_effect=lambda: {
            "cwd": str(service.config.cwd),
            "workspace_name": service.config.cwd.name,
            "git_branch": None,
        }
    )

    monkeypatch.setattr(
        "kryth.bridge.service.load_config",
        lambda cwd: SimpleNamespace(
            cwd=Path(cwd),
            execution_mode="default",
            approval="ask",
            model_name="test-model",
        ),
    )

    await service._handle_set_cwd({"cwd": str(child_dir)}, rid="req-1")

    assert service.config.cwd == child_dir.resolve()
    command_results = [
        call.args[1]
        for call in service.emit.call_args_list
        if call.args[0] == "command_result"
    ]
    assert len(command_results) == 1
    assert command_results[0]["ok"] is True
    assert Path(command_results[0]["data"]["cwd"]) == child_dir.resolve()
