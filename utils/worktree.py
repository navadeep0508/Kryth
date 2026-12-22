"""Backward-compatible import shim for the subagent worktree manager."""

from tools.subagents.worktree import WorktreeManager, create_worktree_manager

__all__ = ["WorktreeManager", "create_worktree_manager"]
