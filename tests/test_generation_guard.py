"""Generation output validation tests (Phase 3.1).

A model answer is only a page when it is a complete document with content.
Empty, over-budget, truncated and content-free answers must fail loudly.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from benchmarks.ui_quality import generate_case
from benchmarks.ui_quality.generation_guard import validate_html, visible_text_length

GOOD = """<!DOCTYPE html>
<html lang="en"><head><title>Dashboard</title>
<style>body { background: #0b1120; color: #e2e8f0; }</style></head>
<body>
<nav><a href="#main">Main</a></nav>
<main id="main"><h1>Deployments</h1>
<p>This page lists the deployments for the current environment, with status,
duration and the commit that produced each release. It has enough text to pass
the minimum content check, because a page that renders one word is not a page.</p>
<section><h2>Builds</h2><p>Three builds ran in the last hour and all of them
finished successfully. The table below shows the details of each build.</p></section>
</main>
</body></html>
"""


def test_complete_document_passes():
    verdict = validate_html(GOOD)
    assert verdict.ok, verdict.problems
    assert verdict.status == "ok"
    assert verdict.html_sha256
    assert verdict.text_chars > 200


def test_empty_output_fails():
    verdict = validate_html("")
    assert not verdict.ok
    assert verdict.status == "empty"
    assert "empty-output" in verdict.problems[0]


def test_whitespace_only_output_fails():
    verdict = validate_html("   \n\t  ")
    assert not verdict.ok
    assert verdict.status == "empty"


def test_budget_exhaustion_is_named_even_with_content():
    verdict = validate_html(GOOD, finish_reason="length")
    assert not verdict.ok
    assert verdict.status == "budget-exhausted"
    assert "finish_reason" in verdict.problems[0]


def test_truncated_document_fails():
    truncated = GOOD[: GOOD.find("</main>")]
    verdict = validate_html(truncated)
    assert not verdict.ok
    assert verdict.status == "truncated"
    assert any("</body></html>" in problem for problem in verdict.problems)


def test_unclosed_block_markup_fails():
    html = """<!DOCTYPE html><html><body><main><div><section>
    <h1>Title</h1><p>Some text that is long enough to pass the text minimum?
    No, this fixture is intentionally short and unbalanced.</p>
    </main></body></html>"""
    verdict = validate_html(html, min_text_chars=10)
    assert not verdict.ok
    assert any("opened more often than closed" in problem for problem in verdict.problems)


def test_fragment_without_document_fails():
    verdict = validate_html("<div>just a fragment</div>" * 40)
    assert not verdict.ok
    assert any("invalid-document" in problem for problem in verdict.problems)


def test_page_without_visible_content_fails():
    html = "<!DOCTYPE html><html><body><div></div><script>console.log(1)</script></body></html>"
    verdict = validate_html(html)
    assert not verdict.ok
    assert any("missing-content" in problem for problem in verdict.problems)


def test_required_markup_must_be_present():
    verdict = validate_html(GOOD, requires=("<nav", "<main", "<table"))
    assert not verdict.ok
    assert verdict.status == "missing-content"
    assert "table" in verdict.problems[-1]


def test_visible_text_length_ignores_markup_and_scripts():
    assert visible_text_length("<p>Hello</p>") == 5
    assert visible_text_length("<script>let x = 'hello';</script><p>Hi</p>") == 2


# -- generate() must never write a failure as a success --------------------


@pytest.fixture()
def isolated_case(tmp_path, monkeypatch):
    monkeypatch.setattr(generate_case, "OUT_ROOT", tmp_path / "cases")
    monkeypatch.setattr(generate_case, "LOCK_ROOT", tmp_path / "locks")
    monkeypatch.setattr(generate_case, "read_prompt", lambda case_id: "make a page")
    monkeypatch.setattr(generate_case, "read_required_markup", lambda case_id: ())
    monkeypatch.setattr(generate_case, "_build_config", lambda: (object(), "test-model"))
    return tmp_path


def _attempt(text: str, finish_reason: str | None = None):
    async def _one(prompt, cfg, timeout):
        return {
            "raw_text": text,
            "finish_reason": finish_reason,
            "usage": {"completion_tokens": 10, "reasoning_tokens": 0, "prompt_tokens": 5},
            "duration_s": 0.1,
        }

    return _one


def test_failed_generation_does_not_write_generated_html(isolated_case, monkeypatch):
    monkeypatch.setattr(generate_case, "_one_attempt", _attempt(""))
    record = asyncio.run(generate_case.generate("demo_case", timeout=5, attempts=1))
    assert record["ok"] is False
    assert record["status"] == "failed"
    assert record["generated_html_written"] is False
    assert not (isolated_case / "cases" / "demo_case" / "generated.html").exists()
    saved = json.loads((isolated_case / "cases" / "demo_case" / "generation.json").read_text())
    assert saved["ok"] is False
    assert saved["attempts"][0]["status"] == "empty"


def test_retry_accepts_the_first_valid_attempt(isolated_case, monkeypatch):
    calls = {"count": 0}

    async def _one(prompt, cfg, timeout):
        calls["count"] += 1
        text = "" if calls["count"] == 1 else GOOD
        return {
            "raw_text": text,
            "finish_reason": "stop",
            "usage": None,
            "duration_s": 0.1,
        }

    monkeypatch.setattr(generate_case, "_one_attempt", _one)
    record = asyncio.run(generate_case.generate("demo_case", timeout=5, attempts=2))
    assert record["ok"] is True
    assert calls["count"] == 2
    written = isolated_case / "cases" / "demo_case" / "generated.html"
    assert written.exists()
    assert record["html_sha256"] == generate_case.sha256_bytes(written.read_bytes())


def test_retry_exhaustion_reports_every_failure(isolated_case, monkeypatch):
    monkeypatch.setattr(generate_case, "_one_attempt", _attempt("", finish_reason="length"))
    record = asyncio.run(generate_case.generate("demo_case", timeout=5, attempts=2))
    assert record["ok"] is False
    assert len(record["attempts"]) == 2
    assert all(attempt["status"] == "empty" for attempt in record["attempts"])
    assert not (isolated_case / "cases" / "demo_case" / "generated.html").exists()
