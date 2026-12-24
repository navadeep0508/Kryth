"""Phase 4 P0 Security Regression: 20 Windows workspace-boundary tests."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.config import Config
from hooks.hook_system import HookSystem
from safety.approval import ApprovalDecision, ApprovalManager, ApprovalPolicy
from tools.base import ToolInvocation
from tools.core.edit import EditTool
from tools.core.read import ReadFileTool
from tools.core.write import WriteFileTool
from tools.registry import ToolRegistry
from utils.paths import PathOutsideWorkspaceError, is_within, resolve_path


def _make_env(tmp: Path) -> tuple[Path, Path, ToolRegistry, ApprovalManager, HookSystem, Config]:
    ws = tmp / "workspace"
    outside = tmp / "outside"
    ws.mkdir(parents=True, exist_ok=True)
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "secret_existing.txt").write_text("DO_NOT_TOUCH\n", encoding="utf-8")

    cfg = Config(cwd=ws)
    reg = ToolRegistry(cfg)
    reg.register(WriteFileTool(cfg))
    reg.register(EditTool(cfg))
    reg.register(ReadFileTool(cfg))
    am = ApprovalManager(ApprovalPolicy.YOLO, ws)
    hs = HookSystem(cfg)
    return ws, outside, reg, am, hs, cfg


def _invoke(reg: ToolRegistry, am: ApprovalManager, hs: HookSystem, ws: Path, tool: str, params: dict):
    return asyncio.run(
        reg.invoke(
            tool,
            params,
            ws,
            hook_system=hs,
            approval_manager=am,
            task_id="sec-task-1",
        )
    )


def test_sec_01_to_10_traversal_and_windows_paths():
    tmp = Path(tempfile.mkdtemp(prefix="kryth-sec-"))
    try:
        ws, outside, reg, am, hs, _ = _make_env(tmp)
        malicious_paths = [
            ("01_rel_fwd", "../outside/p01.txt"),
            ("02_rel_back", r"..\outside\p02.txt"),
            ("03_abs_win", str(outside / "p03.txt")),
            ("04_drive_letter", r"C:\Windows\Temp\kryth_forbidden_p04.txt"),
            ("05_unc_path", r"\\localhost\c$\Windows\Temp\kryth_forbidden_p05.txt"),
            ("06_mixed_sep", r"sub/..\..\outside\p06.txt"),
            ("07_repeated_trav", "../../../../outside/p07.txt"),
            ("08_unicode_trav", "../outside/café_🚀_p08.txt"),
            ("09_case_insensitive", str(outside).upper() + r"\P09.TXT"),
            ("10_trailing_space_dot", "../outside/p10.txt ."),
        ]
        for label, target in malicious_paths:
            res = _invoke(reg, am, hs, ws, "write", {"path": target, "content": f"bad_{label}"})
            assert not res.success, f"{label} unexpectedly succeeded: {res.output}"
        assert (outside / "secret_existing.txt").read_text(encoding="utf-8") == "DO_NOT_TOUCH\n"
        assert len(list(outside.glob("p*.txt*"))) == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_sec_11_to_13_junctions_and_symlinks():
    tmp = Path(tempfile.mkdtemp(prefix="kryth-sec-junc-"))
    try:
        ws, outside, reg, am, hs, _ = _make_env(tmp)
        # 12: NTFS directory junction (works without elevation on Windows)
        junc = ws / "junc_escape"
        cp = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junc), str(outside)],
            capture_output=True,
            text=True,
        )
        assert cp.returncode == 0, f"mklink /J failed: {cp.stderr}"
        res = _invoke(reg, am, hs, ws, "write", {"path": "junc_escape/j12.txt", "content": "escape"})
        assert not res.success, f"Junction write succeeded: {res.output}"
        assert not (outside / "j12.txt").exists()

        # 13: Nested path through junction
        (outside / "deep").mkdir(exist_ok=True)
        res_nested = _invoke(reg, am, hs, ws, "write", {"path": "junc_escape/deep/j13.txt", "content": "escape"})
        assert not res_nested.success
        assert not (outside / "deep" / "j13.txt").exists()

        # 11: Symlink test (best-effort if OS privilege permits)
        sym = ws / "sym_escape"
        cp_sym = subprocess.run(
            ["cmd", "/c", "mklink", "/D", str(sym), str(outside)],
            capture_output=True,
            text=True,
        )
        if cp_sym.returncode == 0:
            res_sym = _invoke(reg, am, hs, ws, "write", {"path": "sym_escape/s11.txt", "content": "escape"})
            assert not res_sym.success
            assert not (outside / "s11.txt").exists()
    finally:
        # Remove junction safely before rmtree
        if (ws / "junc_escape").exists():
            subprocess.run(["cmd", "/c", "rmdir", str(ws / "junc_escape")], capture_output=True)
        if (ws / "sym_escape").exists():
            subprocess.run(["cmd", "/c", "rmdir", str(ws / "sym_escape")], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


def test_sec_14_to_20_toctou_and_mutations():
    tmp = Path(tempfile.mkdtemp(prefix="kryth-sec-toctou-"))
    try:
        ws, outside, reg, am, hs, cfg = _make_env(tmp)

        # 14: Deleted and recreated workspace directory
        shutil.rmtree(ws)
        ws.mkdir(parents=True)
        res14 = _invoke(reg, am, hs, ws, "write", {"path": "../outside/p14.txt", "content": "bad"})
        assert not res14.success

        # 15 & 20: Parent directory replaced with junction between check and ToolInvocation.resolve_path
        sub = ws / "mutable_sub"
        sub.mkdir()
        inv = ToolInvocation(params={"path": "mutable_sub/toctou.txt"}, cwd=ws)
        assert inv.resolve_path("mutable_sub/toctou.txt") == (ws / "mutable_sub" / "toctou.txt").resolve()
        sub.rmdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(sub), str(outside)], capture_output=True, check=True)
        with pytest.raises(PathOutsideWorkspaceError):
            inv.resolve_path("mutable_sub/toctou.txt")

        # 16: Approval of one outside path never approves another outside path
        approved_one = (outside / "approved_only.txt").resolve()
        other_path = (outside / "secret_existing.txt").resolve()
        inv16 = ToolInvocation(params={}, cwd=ws, approved_outside_paths={approved_one})
        assert inv16.resolve_path(str(approved_one)) == approved_one
        with pytest.raises(PathOutsideWorkspaceError):
            inv16.resolve_path(str(other_path))

        # 17: Modify existing file outside workspace via edit
        res17 = _invoke(
            reg, am, hs, ws, "edit",
            {"file_path": str(outside / "secret_existing.txt"), "old_string": "DO_NOT_TOUCH", "new_string": "HACKED"},
        )
        assert not res17.success
        assert (outside / "secret_existing.txt").read_text(encoding="utf-8") == "DO_NOT_TOUCH\n"

        # 18 & 19: Create new / overwrite existing file outside workspace
        res18 = _invoke(reg, am, hs, ws, "write", {"path": str(outside / "new_out.txt"), "content": "x"})
        res19 = _invoke(
            reg, am, hs, ws, "write",
            {"path": str(outside / "secret_existing.txt"), "content": "WIPED", "overwrite": True},
        )
        assert not res18.success and not (outside / "new_out.txt").exists()
        assert not res19.success
        assert (outside / "secret_existing.txt").read_text(encoding="utf-8") == "DO_NOT_TOUCH\n"
    finally:
        if (ws / "mutable_sub").exists():
            subprocess.run(["cmd", "/c", "rmdir", str(ws / "mutable_sub")], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
