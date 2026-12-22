from pathlib import Path

import pytest

from config.config import Config
from tools.base import ToolInvocation
from tools.core.test_runner import TestRunnerTool
from tools.subagents.subagents import ParallelSubagentTool


@pytest.mark.asyncio
async def test_test_runner_detects_pytest_and_runs_selected_file(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='sample'\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_sample.py").write_text(
        "def test_ok():\n    assert True\n",
        encoding="utf-8",
    )
    tool = TestRunnerTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation(
            params={"framework": "pytest", "files": ["tests/test_sample.py"]},
            cwd=tmp_path,
        )
    )
    assert result.success
    assert result.metadata["framework"] == "pytest"
    assert result.metadata["exit_code"] == 0


@pytest.mark.asyncio
async def test_test_runner_reports_failed_test(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='sample'\n", encoding="utf-8")
    (tmp_path / "test_failure.py").write_text(
        "def test_failure():\n    assert False\n",
        encoding="utf-8",
    )
    tool = TestRunnerTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation(
            params={"framework": "pytest", "files": ["test_failure.py"]},
            cwd=tmp_path,
        )
    )
    assert not result.success
    assert result.metadata["exit_code"] != 0
    assert result.metadata["framework"] == "pytest"


@pytest.mark.asyncio
async def test_parallel_subagents_reject_overlapping_file_ownership(tmp_path: Path) -> None:
    tool = ParallelSubagentTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation(
            params={
                "tasks": [
                    {"name": "one", "goal": "edit a", "allowed_files": ["src/a.py"]},
                    {"name": "two", "goal": "edit b", "allowed_files": ["src/a.py"]},
                ],
                "max_parallel": 2,
            },
            cwd=tmp_path,
        )
    )
    assert not result.success
    assert "overlapping file ownership" in (result.error or "")
