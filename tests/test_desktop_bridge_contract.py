"""Contract tests verifying the KRYTH Desktop bridge metadata and workspace invariants."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_desktop_describe_contract(tmp_path: Path) -> None:
    """Verify `python -m kryth.bridge --describe` returns the fields expected by Tauri."""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "kryth.bridge",
            "--describe",
            "--cwd",
            str(REPO_ROOT),
            "--data-root",
            str(tmp_path),
        ],
        cwd=str(REPO_ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["serviceName"] == "kryth-bridge"
    assert data["bridgeProtocolVersion"] == "1.0"
    assert "ws" in data["modes"]
    assert Path(data["discoveryPath"]).name == "bridge.discovery.json"
