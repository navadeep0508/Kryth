from tools.core.directories import ListDirectoriesTool
from tools.core.read import ReadFileTool
from tools.core.write import WriteFileTool
from tools.core.edit import EditTool
from tools.core.multi_write import MultiWriteTool
from tools.core.apply_patch import ApplyPatchTool
from tools.core.ask_user import AskUserTool
from tools.core.bash import BashTool
from tools.core.grep import GrepTool
from tools.core.glob import GlobTool
from tools.core.plan import PlanTool
from tools.core.terminal import (
    TerminalStartTool,
    TerminalStatusTool,
    TerminalLogsTool,
    TerminalInputTool,
    TerminalStopTool,
    TerminalRestartTool,
    TerminalListTool,
)

from tools.network.search import WebSearchTool
from tools.network.fetch import WebFetchTool

from tools.memory.memory import MemoryTool
from tools.core.artifacts import RequestPlanReviewTool, UpdateArtifactTool
from tools.core.test_runner import TestRunnerTool

from tools.base import Tool

__all__ = [
    'ReadFileTool',
    'WriteFileTool',
    'EditTool',
    'MultiWriteTool',
    'ApplyPatchTool',
    'AskUserTool',
    'BashTool',
    'ListDirectoriesTool',
    'GrepTool',
    'GlobTool',
    'WebSearchTool',
    'WebFetchTool',
    'PlanTool',
    'MemoryTool',
    'UpdateArtifactTool',
    'RequestPlanReviewTool',
    'TerminalStartTool',
    'TerminalStatusTool',
    'TerminalLogsTool',
    'TerminalInputTool',
    'TerminalStopTool',
    'TerminalRestartTool',
    'TerminalListTool',
    'TestRunnerTool',
]

def get_all_core_tools() -> list[Tool]:
    return [
        ReadFileTool,
        WriteFileTool,
        EditTool,
        MultiWriteTool,
        ApplyPatchTool,
        AskUserTool,
        BashTool,
        ListDirectoriesTool,
        GrepTool,
        GlobTool,
        WebSearchTool,
        WebFetchTool,
        PlanTool,
        MemoryTool,
        UpdateArtifactTool,
        RequestPlanReviewTool,
        TerminalStartTool,
        TerminalStatusTool,
        TerminalLogsTool,
        TerminalInputTool,
        TerminalStopTool,
        TerminalRestartTool,
        TerminalListTool,
        TestRunnerTool,
    ]
