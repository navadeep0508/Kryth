from __future__ import annotations

import asyncio
from pathlib import Path

from config.config import Config
from tools.base import ToolInvocation
from tools.browser.navigation_recovery import is_error_page_url
from tools.core.glob import GlobTool
from tools.core.plan import PlanTool


def test_glob_brace_expansion_and_default_noise_pruning(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.ts").write_text("export {}\n", encoding="utf-8")
    (tmp_path / "src" / "Button.tsx").write_text("export {}\n", encoding="utf-8")
    (tmp_path / "src" / "ignore.css").write_text("body {}\n", encoding="utf-8")

    # Noise directories that must be pruned by default
    for noise_dir in ("node_modules/pkg", ".venv/lib", "target/debug", ".git/objects"):
        d = tmp_path / noise_dir
        d.mkdir(parents=True)
        (d / "noise.ts").write_text("export {}\n", encoding="utf-8")

    tool = GlobTool(Config(cwd=tmp_path))
    result = asyncio.run(
        tool.execute(ToolInvocation(params={"pattern": "**/*.{ts,tsx}"}, cwd=tmp_path))
    )
    assert result.success is True
    lines = [line.replace("\\", "/") for line in result.output.splitlines() if line.strip()]
    assert "src/app.ts" in lines
    assert "src/Button.tsx" in lines
    assert not any("ignore.css" in line for line in lines)
    assert not any(
        bad in line
        for line in lines
        for bad in ("node_modules/", ".venv/", "target/", ".git/")
    )

    # Explicit search inside an ignored directory should still return matches
    explicit = asyncio.run(
        tool.execute(
            ToolInvocation(
                params={"pattern": "**/*.ts", "path": str(tmp_path / "node_modules")},
                cwd=tmp_path,
            )
        )
    )
    assert explicit.success is True
    assert "noise.ts" in explicit.output


def test_plan_tool_resolves_step_ids_across_formats_and_instances(tmp_path: Path):
    cfg = Config(cwd=tmp_path)
    tool = PlanTool(cfg)

    r1 = asyncio.run(
        tool.execute(
            ToolInvocation(
                params={"action": "add", "id": "step_alpha", "content": "Inspect bridge logs"},
                cwd=tmp_path,
            )
        )
    )
    r2 = asyncio.run(
        tool.execute(
            ToolInvocation(
                params={"action": "add", "id": "step_beta", "content": "Verify desktop build"},
                cwd=tmp_path,
            )
        )
    )
    assert r1.success and r2.success

    # Simulate fresh PlanTool instance restoring from persistent supervisor checkpoint
    restored = PlanTool(Config(cwd=tmp_path))

    # Bracketed + uppercase exact match
    c1 = asyncio.run(
        restored.execute(
            ToolInvocation(
                params={
                    "action": "complete",
                    "id": "[STEP_ALPHA]",
                    "verification": "Inspected bridge logs and saw healthy WS startup",
                },
                cwd=tmp_path,
            )
        )
    )
    assert c1.success is True

    # 1-based index resolution against remaining/existing steps
    c2 = asyncio.run(
        restored.execute(
            ToolInvocation(
                params={
                    "action": "complete",
                    "id": "2",
                    "verification": "Verified npm run build succeeded with exit code 0",
                },
                cwd=tmp_path,
            )
        )
    )
    assert c2.success is True

    # Verify list renders both completed steps
    listed = asyncio.run(restored.execute(ToolInvocation(params={"action": "list"}, cwd=tmp_path)))
    assert listed.success is True
    assert "[x]" in listed.output or "completed" in listed.output.lower()


def test_is_error_page_url_detects_browser_internal_error_pages():
    assert is_error_page_url("chrome-error://chromewebdata/") is True
    assert is_error_page_url("edge-error://chromewebdata/") is True
    assert is_error_page_url("about:neterror?e=connectionRefused") is True
    assert is_error_page_url("about:blank") is False
    assert is_error_page_url("http://localhost:1420/") is False
    assert is_error_page_url("https://example.com") is False
