"""Launcher for KRYTH's OpenTUI frontend with legacy TUI fallback support."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

from config.config import Config


def get_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def get_tui_dir() -> Path:
    return get_repo_root() / "tui"


def is_opentui_available() -> tuple[bool, str | None]:
    """Check whether Bun and the OpenTUI frontend workspace are ready to run."""
    bun = shutil.which("bun")
    if not bun:
        return False, "Bun runtime not found on PATH."

    tui_dir = get_tui_dir()
    entry = tui_dir / "src" / "index.tsx"
    if not entry.is_file():
        return False, f"OpenTUI entry not found at {entry}."

    deps = tui_dir / "node_modules" / "@opentui" / "core"
    if not deps.is_dir():
        return False, f"OpenTUI dependencies not installed in {tui_dir}."

    return True, None


def launch_opentui(
    config: Config,
    *,
    resume: str | None = None,
    upgrade_notice: str | None = None,
) -> int | None:
    """Launch the OpenTUI React frontend if available.

    Returns the child process exit code, or None if OpenTUI is unavailable
    and the caller should fall back to the legacy Rich/prompt_toolkit REPL.
    """
    available, _reason = is_opentui_available()
    if not available:
        return None

    bun = shutil.which("bun")
    if not bun:
        return None

    repo_root = get_repo_root()
    tui_dir = get_tui_dir()
    entry = tui_dir / "src" / "index.tsx"

    cmd = [bun, "run", str(entry), "--cwd", str(config.cwd)]
    if resume:
        cmd.extend(["--resume", resume])
    if upgrade_notice:
        cmd.extend(["--upgrade-notice", upgrade_notice])

    env = os.environ.copy()
    env["KRYTH_PYTHON"] = sys.executable
    env["KRYTH_REPO_ROOT"] = str(repo_root)
    env["KRYTH_CWD"] = str(config.cwd)

    previous_sigint = signal.getsignal(signal.SIGINT)
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        proc = subprocess.run(cmd, cwd=str(tui_dir), env=env, check=False)
        return proc.returncode
    finally:
        signal.signal(signal.SIGINT, previous_sigint)
