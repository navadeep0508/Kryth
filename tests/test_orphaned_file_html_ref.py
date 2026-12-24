"""Regression test for find_orphaned_files recognizing HTML script/link references."""

from __future__ import annotations

from pathlib import Path

from agent.harness.code_analysis import find_orphaned_files


def test_html_script_reference_prevents_false_orphan(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    app_js = tmp_path / "app.js"
    index.write_text('<!doctype html><html><body><script src="app.js"></script></body></html>', encoding="utf-8")
    app_js.write_text("console.log('ready');\n", encoding="utf-8")

    findings = find_orphaned_files(tmp_path, [app_js])
    assert findings == []
