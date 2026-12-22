"""Phase 4 regression tests for Python streaming progress and stderr forwarding."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
import threading

import pytest

from config.config import Config
from kryth.bridge.service import KrythService


@pytest.mark.asyncio
async def test_service_sync_progress_from_worker_thread(tmp_path):
    events = []

    async def emit(ev):
        events.append(ev)

    cfg = Config(cwd=tmp_path)
    service = KrythService(cfg, emit)
    service._progress_drain_task = asyncio.create_task(service._drain_progress_queue())
    service._active_call_id = "call-thread-1"
    service._active_tool_name = "bash"

    loop = asyncio.get_running_loop()
    loop_thread_id = threading.get_ident()

    def worker():
        assert threading.get_ident() != loop_thread_id
        # Simulate _open_agent's thread-safe progress enqueue
        loop.call_soon_threadsafe(
            service._progress_queue.put_nowait,
            ("tool_progress", {"call_id": "call-thread-1", "name": "bash", "chunk": "line from thread\n"}),
        )

    await asyncio.to_thread(worker)
    await service._flush_progress()
    service._progress_queue.put_nowait(None)
    await service._progress_drain_task

    progress_events = [e for e in events if e.type == "tool_progress"]
    assert len(progress_events) == 1
    assert progress_events[0].data["call_id"] == "call-thread-1"
    assert "line from thread" in progress_events[0].data["chunk"]


@pytest.mark.asyncio
async def test_shell_adapter_streams_stderr_progress(tmp_path):
    from tools.core.shells import _adapter_for, detect_available_shells

    shells = detect_available_shells()
    adapter = _adapter_for(shells[0])
    seen: list[str] = []

    script = tmp_path / "emit_err.py"
    script.write_text("import sys\nsys.stderr.write('err-chunk\\n')\nsys.stderr.flush()\n", encoding="utf-8")
    import os
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    cmd = f"python {script.name}"
    result = await adapter.execute(cmd, cwd=tmp_path, progress_callback=seen.append)
    assert result.exit_code == 0
    assert any("err-chunk" in chunk for chunk in seen)
