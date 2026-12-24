"""Shared isolated fixtures for KRYTH tool reliability certification."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from config.config import ApprovalPolicy
from config.loader import load_config
from hooks.hook_system import HookSystem
from safety.approval import ApprovalManager
from tools.registry import ToolRegistry, create_default_registry


@pytest.fixture
def cert_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    return ws


@pytest.fixture
def cert_harness(cert_workspace: Path):
    cfg = load_config(cwd=cert_workspace)
    cfg.approval = ApprovalPolicy.AUTO
    reg = create_default_registry(cfg)
    hooks = HookSystem(cfg)
    approval = ApprovalManager(
        ApprovalPolicy.AUTO,
        cert_workspace,
        confirmation_callback=None,
    )

    async def call(name: str, params: dict[str, Any], cwd: Path | None = None):
        return await reg.invoke(
            name,
            params,
            cwd=cwd or cert_workspace,
            hook_system=hooks,
            approval_manager=approval,
        )

    return cfg, reg, call
