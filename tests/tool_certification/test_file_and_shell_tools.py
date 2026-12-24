"""Isolated, edge-case, workflow, and concurrency tests for file, shell, terminal, and test_runner tools."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# File Operations: write, read, edit, apply_patch, multi_write,
#                  list_directories, grep, glob
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_write_and_read_positive_and_edge_cases(cert_workspace: Path, cert_harness) -> None:
    _, _, call = cert_harness

    # 1. Nested directory creation + Unicode content
    target = "nested/dir/unicode_notes.txt"
    unicode_text = "Line 1: café résumé 日本語 🚀\nLine 2: α + β = γ\n"
    res = await call(
        "write",
        {"path": target, "content": unicode_text, "create_directories": True},
    )
    assert res.success, res.error
    assert (cert_workspace / target).read_text(encoding="utf-8") == unicode_text

    # Read back
    read_res = await call("read", {"path": target})
    assert read_res.success, read_res.error
    assert "café résumé" in read_res.output
    assert "🚀" in read_res.output

    # 2. Existing-file overwrite=False must reject; overwrite=True must succeed
    no_overwrite = await call(
        "write",
        {"path": target, "content": "replaced", "overwrite": False},
    )
    assert not no_overwrite.success
    assert (cert_workspace / target).read_text(encoding="utf-8") == unicode_text

    yes_overwrite = await call(
        "write",
        {"path": target, "content": "replaced\n", "overwrite": True},
    )
    assert yes_overwrite.success, yes_overwrite.error
    assert (cert_workspace / target).read_text(encoding="utf-8") == "replaced\n"

    # 3. Empty file
    empty_res = await call("write", {"path": "empty.txt", "content": ""})
    assert empty_res.success, empty_res.error
    empty_read = await call("read", {"path": "empty.txt"})
    assert empty_read.success, empty_read.error

    # 4. Large file (> 120 KB) + offset/limit pagination
    large_lines = [f"line-{i:05d}: payload-data-0123456789\n" for i in range(4000)]
    large_content = "".join(large_lines)
    assert len(large_content.encode("utf-8")) > 120_000
    large_write = await call("write", {"path": "large.log", "content": large_content})
    assert large_write.success, large_write.error

    large_read = await call("read", {"path": "large.log", "offset": 3995, "limit": 10})
    assert large_read.success, large_read.error
    assert "line-03995" in large_read.output

    # 5. Missing path & invalid path (outside workspace)
    missing_read = await call("read", {"path": "does_not_exist_999.txt"})
    assert not missing_read.success

    outside_write = await call("write", {"path": "../outside_cert.txt", "content": "nope"})
    assert not outside_write.success

    # 6. Regression: read(missing) -> write(file) -> read(file) must not trigger RETRY_BLOCKED
    r_before = await call("read", {"path": "after_write.txt"})
    assert not r_before.success
    w_created = await call("write", {"path": "after_write.txt", "content": "created_ok\n"})
    assert w_created.success, w_created.error
    r_after = await call("read", {"path": "after_write.txt"})
    assert r_after.success, r_after.error
    assert "created_ok" in r_after.output


@pytest.mark.asyncio
async def test_edit_apply_patch_multi_write_negative_and_positive(
    cert_workspace: Path, cert_harness
) -> None:
    _, _, call = cert_harness

    await call(
        "write",
        {
            "path": "app.py",
            "content": "def greet(name: str) -> str:\n    return f'Hello, {name}'\n",
        },
    )

    # Positive edit
    edit_ok = await call(
        "edit",
        {
            "path": "app.py",
            "old_string": "return f'Hello, {name}'",
            "new_string": "return f'Hi, {name}!'",
        },
    )
    assert edit_ok.success, edit_ok.error
    assert "Hi, {name}!" in (cert_workspace / "app.py").read_text(encoding="utf-8")

    # Negative edit (non-matching old_string)
    edit_miss = await call(
        "edit",
        {
            "path": "app.py",
            "old_string": "NONEXISTENT_SNIPPET",
            "new_string": "x",
        },
    )
    assert not edit_miss.success

    # Positive apply_patch (KRYTH SEARCH/REPLACE patch format)
    patch_text = (
        "*** Begin Patch\n"
        "*** Update File: app.py\n"
        "<<<<<<< SEARCH\n"
        "    return f'Hi, {name}!'\n"
        "=======\n"
        "    return f'Welcome, {name}!'\n"
        ">>>>>>> REPLACE\n"
        "*** End Patch\n"
    )
    patch_ok = await call("apply_patch", {"patch": patch_text})
    assert patch_ok.success, patch_ok.error
    assert "Welcome, {name}!" in (cert_workspace / "app.py").read_text(encoding="utf-8")

    # Negative apply_patch (no matching context)
    bad_patch = (
        "*** Begin Patch\n"
        "*** Update File: app.py\n"
        "<<<<<<< SEARCH\n"
        "    nonexistent_line_context\n"
        "=======\n"
        "    replacement\n"
        ">>>>>>> REPLACE\n"
        "*** End Patch\n"
    )
    patch_miss = await call("apply_patch", {"patch": bad_patch})
    assert not patch_miss.success

    # Positive multi_write
    mw_ok = await call(
        "multi_write",
        {
            "files": [
                {"path": "pkg/a.py", "content": "A = 1\n", "create_directories": True},
                {"path": "pkg/b.py", "content": "B = 2\n", "create_directories": True},
            ]
        },
    )
    assert mw_ok.success, mw_ok.error
    assert (cert_workspace / "pkg/a.py").exists()
    assert (cert_workspace / "pkg/b.py").exists()

    # Partial failure in multi_write (one valid, one outside workspace)
    mw_partial = await call(
        "multi_write",
        {
            "files": [
                {"path": "pkg/c.py", "content": "C = 3\n", "create_directories": True},
                {"path": "../escape.py", "content": "BAD = 1\n"},
            ]
        },
    )
    assert not mw_partial.success
    assert not (cert_workspace.parent / "escape.py").exists()


@pytest.mark.asyncio
async def test_list_directories_glob_and_grep(cert_workspace: Path, cert_harness) -> None:
    _, _, call = cert_harness

    await call("write", {"path": "src/alpha.py", "content": "NEEDLE_TOKEN = 42\n", "create_directories": True})
    await call("write", {"path": "src/beta.txt", "content": "plain text\n", "create_directories": True})

    ld_ok = await call("list_directories", {"path": "."})
    assert ld_ok.success, ld_ok.error
    assert "src" in ld_ok.output

    ld_miss = await call("list_directories", {"path": "nonexistent_dir_xyz"})
    assert not ld_miss.success

    glob_ok = await call("glob", {"pattern": "**/*.py", "path": "."})
    assert glob_ok.success, glob_ok.error
    assert "alpha.py" in glob_ok.output

    glob_empty = await call("glob", {"pattern": "**/*.nonexistent_ext", "path": "."})
    assert glob_empty.success

    grep_ok = await call("grep", {"pattern": "NEEDLE_TOKEN", "path": "."})
    assert grep_ok.success, grep_ok.error
    assert "alpha.py" in grep_ok.output

    grep_empty = await call("grep", {"pattern": "NO_SUCH_PATTERN_99999", "path": "."})
    assert grep_empty.success


# ---------------------------------------------------------------------------
# Shell & Test Runner: bash, test_runner (pytest + vitest)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bash_positive_negative_and_timeout(cert_workspace: Path, cert_harness) -> None:
    _, _, call = cert_harness

    ok = await call("bash", {"command": f'& "{sys.executable}" -c "print(12345)"'})
    assert ok.success, ok.error
    assert "12345" in ok.output

    fail = await call("bash", {"command": f'& "{sys.executable}" -c "import sys; sys.exit(3)"'})
    assert not fail.success

    timed_out = await call(
        "bash",
        {"command": f'& "{sys.executable}" -c "import time; time.sleep(5)"', "timeout": 1},
    )
    assert not timed_out.success


@pytest.mark.asyncio
async def test_test_runner_pytest_and_vitest(cert_workspace: Path, cert_harness) -> None:
    _, _, call = cert_harness

    # Pytest pass + fail + skip in isolated workspace
    await call(
        "write",
        {
            "path": "tests/test_sample.py",
            "content": (
                "import pytest\n"
                "def test_ok():\n"
                "    assert 1 + 1 == 2\n"
                "@pytest.mark.skip(reason='intentional skip')\n"
                "def test_skip():\n"
                "    pass\n"
            ),
            "create_directories": True,
        },
    )
    pt_ok = await call(
        "test_runner",
        {"ecosystem": "python", "framework": "pytest", "files": ["tests/test_sample.py"]},
    )
    assert pt_ok.success, pt_ok.error
    assert "1 passed" in pt_ok.output

    await call(
        "write",
        {
            "path": "tests/test_fail.py",
            "content": "def test_bad():\n    assert 1 == 2\n",
            "create_directories": True,
        },
    )
    pt_fail = await call(
        "test_runner",
        {"ecosystem": "python", "framework": "pytest", "files": ["tests/test_fail.py"]},
    )
    assert not pt_fail.success
    assert "1 failed" in pt_fail.output

    # Invalid test path
    pt_invalid = await call(
        "test_runner",
        {"ecosystem": "python", "framework": "pytest", "files": ["tests/missing_file_xyz.py"]},
    )
    assert not pt_invalid.success

    # Vitest in existing desktop workspace (read-only execution)
    desktop_dir = Path(__file__).resolve().parents[2] / "apps" / "desktop"
    vt_res = await call("test_runner", {"ecosystem": "javascript", "framework": "vitest"}, cwd=desktop_dir)
    assert vt_res.success, vt_res.error
    assert "passed" in vt_res.output.lower()


# ---------------------------------------------------------------------------
# Persistent Terminal Lifecycle & Concurrency
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_terminal_lifecycle_interactive_concurrent_and_errors(
    cert_workspace: Path, cert_harness
) -> None:
    _, _, call = cert_harness

    # Interactive Python REPL session
    name1 = "cert_repl_1"
    name2 = "cert_repl_2"
    try:
        start1 = await call(
            "terminal_start",
            {
                "name": name1,
                "command": f'& "{sys.executable}" -u -c "import sys; print(\'READY\'); line=sys.stdin.readline().strip(); print(\'ECHO:\'+line); sys.stdout.flush()"',
            },
        )
        assert start1.success, start1.error

        # Concurrent second session
        start2 = await call(
            "terminal_start",
            {
                "name": name2,
                "command": f'& "{sys.executable}" -u -c "import sys; print(\'READY2\'); line=sys.stdin.readline().strip(); print(\'ECHO2:\'+line); sys.stdout.flush()"',
            },
        )
        assert start2.success, start2.error

        lst = await call("terminal_list", {"running_only": False})
        assert lst.success, lst.error
        assert name1 in lst.output and name2 in lst.output

        st1 = await call("terminal_status", {"name": name1})
        assert st1.success, st1.error

        inp1 = await call("terminal_input", {"name": name1, "text": "hello_kryth\n"})
        assert inp1.success, inp1.error

        inp2 = await call("terminal_input", {"name": name2, "text": "second_session\n"})
        assert inp2.success, inp2.error

        await asyncio.sleep(0.5)
        logs1 = await call("terminal_logs", {"name": name1, "lines": 50})
        logs2 = await call("terminal_logs", {"name": name2, "lines": 50})
        assert logs1.success and "ECHO:hello_kryth" in logs1.output
        assert logs2.success and "ECHO2:second_session" in logs2.output

        # Restart session 1
        rst = await call("terminal_restart", {"name": name1})
        assert rst.success, rst.error

        # Stop both cleanly
        stop1 = await call("terminal_stop", {"name": name1})
        stop2 = await call("terminal_stop", {"name": name2})
        assert stop1.success and stop2.success

        # Dead-session input & invalid session ID
        dead_inp = await call("terminal_input", {"name": name1, "text": "after_stop\n"})
        assert not dead_inp.success

        bad_status = await call("terminal_status", {"name": "nonexistent_term_xyz"})
        assert not bad_status.success
    finally:
        await call("terminal_stop", {"name": name1})
        await call("terminal_stop", {"name": name2})


# ---------------------------------------------------------------------------
# Concurrency: Parallel read/glob/grep + Workflow A (File + Shell)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_read_tools_and_workflow_a(cert_workspace: Path, cert_harness) -> None:
    _, _, call = cert_harness

    # Workflow A: Create a mini project, inspect, run tests
    await call(
        "write",
        {
            "path": "calc.py",
            "content": "def add(a: int, b: int) -> int:\n    return a + b\n",
        },
    )
    await call(
        "write",
        {
            "path": "test_calc.py",
            "content": "from calc import add\ndef test_add():\n    assert add(2, 3) == 5\n",
        },
    )

    # Concurrent independent read-only calls
    r1, r2, r3, r4 = await asyncio.gather(
        call("read", {"path": "calc.py"}),
        call("read", {"path": "test_calc.py"}),
        call("glob", {"pattern": "*.py", "path": "."}),
        call("grep", {"pattern": "def add", "path": "."}),
    )
    assert all(r.success for r in (r1, r2, r3, r4))
    assert "return a + b" in r1.output
    assert "assert add(2, 3) == 5" in r2.output

    bash_test = await call("bash", {"command": f'& "{sys.executable}" -m pytest -q test_calc.py'})
    assert bash_test.success, bash_test.error
    assert "1 passed" in bash_test.output
