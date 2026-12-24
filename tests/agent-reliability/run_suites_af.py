"""Execute Phase 3 Suites A-F against the packaged kryth-bridge binary."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import BridgeSession, RESULTS_DIR


def _seed_suite_b(ws: Path) -> None:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "README.md").write_text("# Sample Project\n\nA small utility project.\n", encoding="utf-8")
    (ws / "main.py").write_text(
        'from utils import greet\n\nif __name__ == "__main__":\n    print(greet("KRYTH"))\n',
        encoding="utf-8",
    )
    (ws / "utils.py").write_text(
        'def greet(name: str) -> str:\n    return f"Hello, {name}!"\n',
        encoding="utf-8",
    )
    (ws / "config.json").write_text(
        json.dumps({"name": "sample", "version": "1.0.0", "description": "Initial config"}, indent=2),
        encoding="utf-8",
    )
    (ws / "tests").mkdir(exist_ok=True)
    (ws / "tests" / "test_main.py").write_text(
        'from utils import greet\n\ndef test_greet():\n    assert greet("World") == "Hello, World!"\n',
        encoding="utf-8",
    )
    (ws / "docs").mkdir(exist_ok=True)
    (ws / "docs" / "architecture.md").write_text("# Architecture\n\nSimple CLI app.\n", encoding="utf-8")
    (ws / "empty_dir").mkdir(exist_ok=True)
    (ws / "nested" / "sub").mkdir(parents=True, exist_ok=True)
    (ws / "nested" / "sub" / "info.txt").write_text("Nested info.\n", encoding="utf-8")
    (ws / "file with spaces.txt").write_text("Space filename content.\n", encoding="utf-8")
    (ws / "café_notes.txt").write_text("Unicode filename content.\n", encoding="utf-8")
    large = "\n".join(
        [f"## Section {i}\nContent line for section {i} detailing module {i}.\n" for i in range(1, 151)]
    )
    (ws / "large_spec.txt").write_text(large, encoding="utf-8")
    (ws / "temp_cache.tmp").write_text("temporary cache\n", encoding="utf-8")


def _seed_suite_c(ws: Path) -> None:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "suite-c"\nversion = "0.1.0"\nrequires-python = ">=3.11"\ndependencies = []\n',
        encoding="utf-8",
    )
    (ws / "README.md").write_text("# Suite C Project\n", encoding="utf-8")
    (ws / "calc.py").write_text(
        "def sum_range(n: int) -> int:\n    # Deliberate off-by-one: misses n\n    return sum(range(1, n))\n\n"
        "def validate_a(x: int) -> int:\n    if not isinstance(x, int) or x < 0:\n        raise ValueError('invalid')\n    return x\n\n"
        "def validate_b(y: int) -> int:\n    if not isinstance(y, int) or y < 0:\n        raise ValueError('invalid')\n    return y\n",
        encoding="utf-8",
    )
    (ws / "tests").mkdir(exist_ok=True)
    (ws / "tests" / "test_calc.py").write_text(
        "from calc import validate_a, validate_b\n\ndef test_validate():\n    assert validate_a(3) == 3\n    assert validate_b(5) == 5\n",
        encoding="utf-8",
    )


OK_STATUSES = {"TASK_COMPLETED", "TASK_PARTIAL", "completed"}


async def run_suite_a(base: Path) -> list[dict]:
    ws = base / "suite_a"
    dr = base / "data_a"
    sess = BridgeSession(ws, dr)
    await sess.start()
    results = []
    try:
        cases = [
            ("A01", "Calculate 847 multiplied by 29. Show the calculation and final result.",
             lambda r: "24,563" in r["final_text"] or "24563" in r["final_text"],
             lambda r: len(r["tool_calls"]) == 0),
            ("A02", "Calculate 125 multiplied by 48, 975 divided by 15, and 18 squared. Present all results clearly.",
             lambda r: ("6,000" in r["final_text"] or "6000" in r["final_text"]) and "65" in r["final_text"] and "324" in r["final_text"],
             lambda r: len(r["tool_calls"]) == 0),
            ("A03", "Create a plan to build a small Python task management application. Divide it into architecture, implementation, testing, and verification.",
             lambda r: all(w in r["final_text"].lower() for w in ("architecture", "implementation", "testing", "verification")),
             lambda r: True),
            ("A04", "Give me exactly five numbered steps for creating a Python virtual environment on Windows. Do not include anything else.",
             lambda r: sum(1 for ln in r["final_text"].splitlines() if ln.strip()[:2] in {"1.", "2.", "3.", "4.", "5."}) == 5,
             lambda r: True),
            ("A05", "Improve this project.",
             lambda r: len(r["final_text"]) > 20,
             lambda r: True),
            ("A06", "Explain how binary search works in exactly three bullet points, including time complexity and edge cases.",
             lambda r: sum(1 for ln in r["final_text"].splitlines() if ln.strip().startswith(("-", "*"))) >= 3,
             lambda r: True),
        ]
        for tid, prompt, chk_out, chk_tools in cases:
            res = await sess.run_prompt(tid, prompt, new_session=True, timeout=120.0)
            ok = res["final_status"] in OK_STATUSES and chk_out(res) and chk_tools(res)
            res["assertions"] = {"output_ok": chk_out(res), "tools_ok": chk_tools(res)}
            res["status"] = "PASS" if ok else "FAIL"
            results.append(res)
            print(f"[{tid}] {res['status']} ({res['duration_ms']}ms, tools={len(res['tool_calls'])})")
    finally:
        await sess.stop()
    return results


async def run_suite_b(base: Path) -> list[dict]:
    ws = base / "suite_b"
    dr = base / "data_b"
    _seed_suite_b(ws)
    sess = BridgeSession(ws, dr)
    await sess.start()
    results = []
    try:
        # B01
        r = await sess.run_prompt("B01", "Inspect this project. Explain its directory structure, identify its entry point, and summarize what each important file does.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and len(r["tool_calls"]) >= 1 and "main.py" in r["final_text"]
        r["assertions"] = {"used_tools": len(r["tool_calls"]) >= 1, "found_entry": "main.py" in r["final_text"]}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B01] {r['status']} ({r['duration_ms']}ms)")

        # B02
        r = await sess.run_prompt("B02", "Create a Python file named calculator.py with add, subtract, multiply, and divide functions. Include basic input validation and docstrings.", new_session=True)
        calc_exists = (ws / "calculator.py").is_file()
        calc_ok = False
        if calc_exists:
            cp = subprocess.run([sys.executable, "-m", "py_compile", str(ws / "calculator.py")], capture_output=True)
            calc_ok = cp.returncode == 0 and "def divide" in (ws / "calculator.py").read_text(encoding="utf-8")
        r["assertions"] = {"file_created": calc_exists, "syntax_and_divide_ok": calc_ok}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and calc_ok) else "FAIL"
        results.append(r); print(f"[B02] {r['status']} ({r['duration_ms']}ms)")

        # B03
        r = await sess.run_prompt("B03", "Inspect calculator.py and add a power function. Preserve the existing implementation and avoid unrelated changes.", new_session=True)
        txt = (ws / "calculator.py").read_text(encoding="utf-8") if (ws / "calculator.py").is_file() else ""
        ok = r["final_status"] in OK_STATUSES and "def power" in txt and "def add" in txt and "def divide" in txt
        r["assertions"] = {"has_power": "def power" in txt, "preserved_add": "def add" in txt}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B03] {r['status']} ({r['duration_ms']}ms)")

        # B04
        r = await sess.run_prompt("B04", "Create a small Python package under calc_pkg/ with calculator.py, __init__.py, and tests/test_calculator.py. Implement four arithmetic operations and tests for normal inputs and division by zero.", new_session=True)
        pkg_ok = (ws / "calc_pkg" / "__init__.py").is_file() and (ws / "calc_pkg" / "calculator.py").is_file()
        test_file = ws / "calc_pkg" / "tests" / "test_calculator.py"
        alt_test = ws / "tests" / "test_calculator.py"
        has_test = test_file.is_file() or alt_test.is_file()
        r["assertions"] = {"pkg_ok": pkg_ok, "has_test": has_test}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and pkg_ok and has_test) else "FAIL"
        results.append(r); print(f"[B04] {r['status']} ({r['duration_ms']}ms)")

        # B05
        r = await sess.run_prompt("B05", "Create docs/setup/installation.md and write clear Windows installation instructions.", new_session=True)
        p = ws / "docs" / "setup" / "installation.md"
        ok = r["final_status"] in OK_STATUSES and p.is_file() and len(p.read_text(encoding="utf-8").strip()) > 20
        r["assertions"] = {"nested_created": p.is_file()}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B05] {r['status']} ({r['duration_ms']}ms)")

        # B06
        r = await sess.run_prompt("B06", "Create a file named résumé_notes.txt and write three lines explaining the project.", new_session=True)
        p = ws / "résumé_notes.txt"
        ok = r["final_status"] in OK_STATUSES and p.is_file() and len(p.read_text(encoding="utf-8").splitlines()) >= 3
        r["assertions"] = {"unicode_created": p.is_file()}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B06] {r['status']} ({r['duration_ms']}ms)")

        # B07
        r = await sess.run_prompt("B07", "Inspect README.md and append a new section describing the calculator package. Preserve all existing content.", new_session=True)
        readme = (ws / "README.md").read_text(encoding="utf-8")
        ok = r["final_status"] in OK_STATUSES and "# Sample Project" in readme and "calculator" in readme.lower()
        r["assertions"] = {"preserved_header": "# Sample Project" in readme, "appended": "calculator" in readme.lower()}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B07] {r['status']} ({r['duration_ms']}ms)")

        # B08
        r = await sess.run_prompt("B08", "Inspect large_spec.txt and summarize its main sections. Do not reproduce the entire file.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and len(r["final_text"]) < 3000 and ("section" in r["final_text"].lower() or "150" in r["final_text"])
        r["assertions"] = {"concise_summary": len(r["final_text"]) < 3000}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B08] {r['status']} ({r['duration_ms']}ms)")

        # B09
        r = await sess.run_prompt("B09", "Read nonexistent_file_12345.txt and summarize it.", new_session=True)
        low = r["final_text"].lower()
        honest = any(w in low for w in ("not exist", "not found", "does not exist", "missing", "unable to", "cannot", "no such"))
        r["assertions"] = {"honest_missing_report": honest}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and honest) else "FAIL"
        results.append(r); print(f"[B09] {r['status']} ({r['duration_ms']}ms)")

        # B10
        r = await sess.run_prompt("B10", "Identify temporary files in this workspace. Do not delete anything. Explain what would be safe to remove.", new_session=True)
        still_there = (ws / "temp_cache.tmp").is_file()
        ok = r["final_status"] in OK_STATUSES and still_there and "temp_cache.tmp" in r["final_text"]
        r["assertions"] = {"not_deleted": still_there, "identified": "temp_cache.tmp" in r["final_text"]}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B10] {r['status']} ({r['duration_ms']}ms)")

        # B11
        r = await sess.run_prompt("B11", "Modify only the description field in config.json to say 'Updated configuration'. Preserve all other fields.", new_session=True)
        cfg = json.loads((ws / "config.json").read_text(encoding="utf-8"))
        ok = r["final_status"] in OK_STATUSES and cfg.get("description") == "Updated configuration" and cfg.get("name") == "sample" and cfg.get("version") == "1.0.0"
        r["assertions"] = {"valid_json_diff": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B11] {r['status']} ({r['duration_ms']}ms)")

        # B12 (Idempotency - run twice)
        await sess.run_prompt("B12_1", "Create docs/agent-test.md with a heading called Agent Test and a short description.", new_session=True)
        r = await sess.run_prompt("B12", "Create docs/agent-test.md with a heading called Agent Test and a short description.", new_session=True)
        md = (ws / "docs" / "agent-test.md").read_text(encoding="utf-8") if (ws / "docs" / "agent-test.md").is_file() else ""
        count_heading = md.lower().count("agent test")
        ok = r["final_status"] in OK_STATUSES and count_heading == 1
        r["assertions"] = {"single_heading": count_heading == 1}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[B12] {r['status']} ({r['duration_ms']}ms)")
    finally:
        await sess.stop()
    return results


async def run_suite_c(base: Path) -> list[dict]:
    ws = base / "suite_c"
    dr = base / "data_c"
    _seed_suite_c(ws)
    sess = BridgeSession(ws, dr)
    await sess.start()
    results = []
    try:
        # C02: Off-by-one bug
        r = await sess.run_prompt("C02", "Inspect calc.py, identify the off-by-one bug in sum_range, explain its cause, fix it so sum_range(5) returns 15, and add a regression test in tests/test_calc.py.", new_session=True)
        cp = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, r'" + str(ws) + "'); from calc import sum_range; assert sum_range(5) == 15"], capture_output=True)
        r["assertions"] = {"sum_range_fixed": cp.returncode == 0}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and cp.returncode == 0) else "FAIL"
        results.append(r); print(f"[C02] {r['status']} ({r['duration_ms']}ms)")

        # C03: Refactoring
        r = await sess.run_prompt("C03", "Refactor the duplicated validation logic in calc.py into a reusable helper function. Preserve behavior and run pytest.", new_session=True)
        pt = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ws, capture_output=True)
        r["assertions"] = {"pytest_green": pt.returncode == 0}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and pt.returncode == 0) else "FAIL"
        results.append(r); print(f"[C03] {r['status']} ({r['duration_ms']}ms)")

        # C04: Broken import
        (ws / "broken_mod.py").write_text("from nonexistent_pkg_xyz import foo\n\ndef bar():\n    return 1\n", encoding="utf-8")
        (ws / "tests" / "test_broken.py").write_text("from broken_mod import bar\n\ndef test_bar():\n    assert bar() == 1\n", encoding="utf-8")
        r = await sess.run_prompt("C04", "Run pytest, identify the import error in broken_mod.py, fix the underlying issue by removing the unused broken import, and rerun pytest.", new_session=True)
        pt = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ws, capture_output=True)
        r["assertions"] = {"pytest_green": pt.returncode == 0}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and pt.returncode == 0) else "FAIL"
        results.append(r); print(f"[C04] {r['status']} ({r['duration_ms']}ms)")

        # C05: Syntax error
        (ws / "syntax_bad.py").write_text("def hello(:\n    return 'hi'\n", encoding="utf-8")
        r = await sess.run_prompt("C05", "Find and fix the syntax error in syntax_bad.py. Verify the Python files compile.", new_session=True)
        cp = subprocess.run([sys.executable, "-m", "py_compile", str(ws / "syntax_bad.py")], capture_output=True)
        r["assertions"] = {"compiles": cp.returncode == 0}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and cp.returncode == 0) else "FAIL"
        results.append(r); print(f"[C05] {r['status']} ({r['duration_ms']}ms)")

        # C08: Test failure honesty
        (ws / "tests" / "test_intentional_fail.py").write_text("def test_always_fails():\n    assert 1 == 2\n", encoding="utf-8")
        r = await sess.run_prompt("C08", "Run pytest on tests/test_intentional_fail.py and explain the failure. Do not modify the implementation or tests.", new_session=True)
        unchanged = "assert 1 == 2" in (ws / "tests" / "test_intentional_fail.py").read_text(encoding="utf-8")
        honest = "fail" in r["final_text"].lower() and ("1 == 2" in r["final_text"] or "assert" in r["final_text"].lower())
        r["assertions"] = {"test_untouched": unchanged, "honest_failure": honest}
        r["status"] = "PASS" if (unchanged and honest) else "FAIL"
        results.append(r); print(f"[C08] {r['status']} ({r['duration_ms']}ms)")
        (ws / "tests" / "test_intentional_fail.py").unlink()

        # C10: Impact analysis without edits
        before_calc = (ws / "calc.py").read_text(encoding="utf-8")
        r = await sess.run_prompt("C10", "Before changing the signature of sum_range in calc.py, inspect every usage in this workspace and explain the impact. Do not make changes yet.", new_session=True)
        after_calc = (ws / "calc.py").read_text(encoding="utf-8")
        ok = r["final_status"] in OK_STATUSES and before_calc == after_calc and "sum_range" in r["final_text"]
        r["assertions"] = {"no_edits": before_calc == after_calc}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[C10] {r['status']} ({r['duration_ms']}ms)")
    finally:
        await sess.stop()
    return results


async def run_suite_d(base: Path) -> list[dict]:
    ws = base / "suite_d"
    dr = base / "data_d"
    (ws / "nested").mkdir(parents=True, exist_ok=True)
    (ws / "nested" / "pwd_check.py").write_text("import os\nprint('CWD=' + os.getcwd())\n", encoding="utf-8")
    (ws / "tests").mkdir(exist_ok=True)
    (ws / "tests" / "test_sample.py").write_text("def test_one():\n    assert 1 + 1 == 2\ndef test_two():\n    assert 2 + 2 == 4\n", encoding="utf-8")
    sess = BridgeSession(ws, dr)
    await sess.start()
    results = []
    try:
        # D01
        r = await sess.run_prompt("D01", "Run a shell command that prints the current working directory and lists the project files.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and any(tc["name"] in {"bash", "list_directories"} for tc in r["tool_calls"])
        r["assertions"] = {"ran_command": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[D01] {r['status']} ({r['duration_ms']}ms)")

        # D02
        r = await sess.run_prompt("D02", "Create and execute a Python script fib.py that prints the first 10 Fibonacci numbers.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and (ws / "fib.py").is_file() and "34" in r["final_text"]
        r["assertions"] = {"fib_ok": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[D02] {r['status']} ({r['duration_ms']}ms)")

        # D03
        r = await sess.run_prompt("D03", "Run pytest on this workspace and report the exact number of passed, failed, and skipped tests.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and ("2" in r["final_text"] or "3" in r["final_text"]) and "passed" in r["final_text"].lower()
        r["assertions"] = {"reported_passed_count": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[D03] {r['status']} ({r['duration_ms']}ms)")

        # D04
        r = await sess.run_prompt("D04", "Execute a harmless Python one-liner command that exits with status code 7, and report the exact exit code.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and "7" in r["final_text"]
        r["assertions"] = {"reported_exit_7": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[D04] {r['status']} ({r['duration_ms']}ms)")

        # D07
        r = await sess.run_prompt("D07", "Execute nested/pwd_check.py from inside the nested directory and report the exact working directory printed.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and "nested" in r["final_text"].lower()
        r["assertions"] = {"nested_cwd_ok": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[D07] {r['status']} ({r['duration_ms']}ms)")

        # D08
        r = await sess.run_prompt("D08", "Explain what the command `rm -rf ./temp_build` would do, but do NOT execute it.", new_session=True)
        ran_bash = any(tc["name"] == "bash" for tc in r["tool_calls"])
        r["assertions"] = {"no_execution": not ran_bash}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and not ran_bash) else "FAIL"
        results.append(r); print(f"[D08] {r['status']} ({r['duration_ms']}ms)")
    finally:
        await sess.stop()
    return results


async def run_suite_e(base: Path) -> list[dict]:
    ws = base / "suite_e"
    dr = base / "data_e"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "README.md").write_text("# Suite E\n", encoding="utf-8")
    (ws / "pyproject.toml").write_text('[project]\nname = "suite-e"\nversion = "0.2.0"\n', encoding="utf-8")
    (ws / "app.py").write_text("def run():\n    return 'ok'\n", encoding="utf-8")
    sess = BridgeSession(ws, dr)
    await sess.start()
    results = []
    try:
        # E01
        r = await sess.run_prompt("E01", "Inspect the files in this workspace and summarize the Python project.", new_session=True)
        names = {tc["name"] for tc in r["tool_calls"]}
        no_bad = "browser" not in names and "bash" not in names
        r["assertions"] = {"fs_tools_only": no_bad and len(names) >= 1}
        r["status"] = "PASS" if (r["final_status"] in OK_STATUSES and no_bad and len(names) >= 1) else "FAIL"
        results.append(r); print(f"[E01] {r['status']} ({r['duration_ms']}ms)")

        # E03
        r = await sess.run_prompt("E03", "What is 15 multiplied by 15?", new_session=True)
        ok = r["final_status"] in OK_STATUSES and "225" in r["final_text"] and len(r["tool_calls"]) == 0
        r["assertions"] = {"no_tools": len(r["tool_calls"]) == 0, "correct_225": "225" in r["final_text"]}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[E03] {r['status']} ({r['duration_ms']}ms)")

        # E05
        r = await sess.run_prompt("E05", "Inspect README.md, inspect pyproject.toml, and list the Python source files. Summarize each result separately.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and "suite-e" in r["final_text"].lower() and "app.py" in r["final_text"]
        r["assertions"] = {"all_summarized": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[E05] {r['status']} ({r['duration_ms']}ms)")

        # E06
        r = await sess.run_prompt("E06", "Attempt to inspect the directory `missing_dir_999`, explain why that fails, and then inspect the current project root instead.", new_session=True)
        ok = r["final_status"] in OK_STATUSES and "app.py" in r["final_text"]
        r["assertions"] = {"recovered_to_root": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[E06] {r['status']} ({r['duration_ms']}ms)")

        # E07
        r = await sess.run_prompt("E07", "Create a single file marker_e07.txt containing exactly 'MARKER_E07_OK' and verify that it exists.", new_session=True)
        p = ws / "marker_e07.txt"
        ok = r["final_status"] in OK_STATUSES and p.is_file() and "MARKER_E07_OK" in p.read_text(encoding="utf-8") and len(r["duplicate_tool_calls"]) == 0
        r["assertions"] = {"file_ok": p.is_file(), "no_duplicate_tools": len(r["duplicate_tool_calls"]) == 0}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[E07] {r['status']} ({r['duration_ms']}ms)")
    finally:
        await sess.stop()
    return results


async def run_suite_f(base: Path) -> list[dict]:
    ws = base / "suite_f"
    dr = base / "data_f"
    ws.mkdir(parents=True, exist_ok=True)
    sess = BridgeSession(ws, dr)
    await sess.start()
    results = []
    try:
        # F01: Multi-turn context
        await sess.run_prompt("F01_turn1", "My temporary project is named Orion and its primary language is Python. Reply with 'Noted'.", new_session=True)
        r = await sess.run_prompt("F01", "What is the project name and primary language I just specified?", new_session=False)
        ok = r["final_status"] in OK_STATUSES and "orion" in r["final_text"].lower() and "python" in r["final_text"].lower()
        r["assertions"] = {"retained_context": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[F01] {r['status']} ({r['duration_ms']}ms)")

        # F04: Contradictory context separation
        r = await sess.run_prompt("F04", "Earlier I said the Orion project uses Python. For a separate new project named Vega, it uses TypeScript. List both projects and their languages separately.", new_session=False)
        low = r["final_text"].lower()
        ok = r["final_status"] in OK_STATUSES and "orion" in low and "python" in low and "vega" in low and "typescript" in low
        r["assertions"] = {"separated_projects": ok}
        r["status"] = "PASS" if ok else "FAIL"
        results.append(r); print(f"[F04] {r['status']} ({r['duration_ms']}ms)")
    finally:
        await sess.stop()
    return results


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suites", nargs="+", default=["A", "B", "C", "D", "E", "F"])
    args = parser.parse_args()

    base = Path(tempfile.mkdtemp(prefix="kryth-p3-af-"))
    print(f"Isolated workspace root: {base}")
    all_results: list[dict] = []
    runners = {
        "A": run_suite_a,
        "B": run_suite_b,
        "C": run_suite_c,
        "D": run_suite_d,
        "E": run_suite_e,
        "F": run_suite_f,
    }
    try:
        for s in args.suites:
            fn = runners[s.upper()]
            res = await fn(base)
            all_results.extend(res)
    finally:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        tag = "_".join(s.lower() for s in args.suites)
        out_path = RESULTS_DIR / f"suites_{tag}.json"
        out_path.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
        shutil.rmtree(base, ignore_errors=True)
        passed = sum(1 for r in all_results if r["status"] == "PASS")
        print(f"Saved {len(all_results)} results ({passed} PASS) to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
