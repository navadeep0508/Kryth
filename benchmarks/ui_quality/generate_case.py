"""Generate one benchmark case page with the KRYTH LLM pipeline.

Uses the same path as the agent: `config.loader.load_config` (provider, model,
endpoint from the user's KRYTH config) plus `client.llm_client.LLMClient`.
No provider credentials are read, printed or copied by this script.

Every attempt gets its own directory and is validated before it can become
`generated.html`. An empty, truncated, over-budget or content-free answer is
recorded as a failure and the command exits non-zero. A failed generation is
never reported as successful.

Usage:
    python benchmarks/ui_quality/generate_case.py --case devtool_dashboard
    python benchmarks/ui_quality/generate_case.py --case dev_portfolio --attempts 2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from client.llm_client import LLMClient  # noqa: E402
from config.loader import load_config  # noqa: E402

from benchmarks.ui_quality.generation_guard import validate_html  # noqa: E402
from benchmarks.ui_quality.run_isolation import (  # noqa: E402
    CaseLock,
    allocate_run_dir,
    sha256_bytes,
    write_json_atomic,
)

CASES_DIR = ROOT / "benchmarks" / "ui_quality" / "benchmark_cases"
OUT_ROOT = ROOT / "benchmarks" / "ui_quality" / "cases"
LOCK_ROOT = ROOT / "benchmarks" / "ui_quality" / ".locks"


def read_prompt(case_id: str) -> str:
    path = CASES_DIR / f"{case_id}.md"
    text = path.read_text(encoding="utf-8")
    start = text.find("## Prompt")
    if start < 0:
        raise SystemExit(f"No '## Prompt' section in {path}")
    body = text[start + len("## Prompt") :]
    lines: list[str] = []
    for line in body.splitlines():
        if line.startswith("## "):
            break
        if line.startswith(">"):
            lines.append(line[1:].lstrip())
    prompt = "\n".join(lines).strip()
    if not prompt:
        raise SystemExit(f"Empty prompt in {path}")
    return (
        prompt
        + "\n\nOutput ONLY the complete HTML file, wrapped in ```html fences. "
        "No other text before or after."
    )


def read_required_markup(case_id: str) -> tuple[str, ...]:
    """Read the optional ``## Required markup`` markers from the case file."""
    path = CASES_DIR / f"{case_id}.md"
    if not path.exists():
        return ()
    text = path.read_text(encoding="utf-8")
    start = text.find("## Required markup")
    if start < 0:
        return ()
    body = text[start + len("## Required markup") :]
    markers: list[str] = []
    for line in body.splitlines():
        if line.startswith("## "):
            break
        for token in line.split("`")[1::2]:
            token = token.strip()
            if token:
                markers.append(token)
    return tuple(markers)


def extract_html(text: str) -> str:
    start = text.find("```html")
    if start == -1:
        start = text.find("```")
    if start != -1:
        start = text.find("\n", start) + 1
        end = text.rfind("```")
        if end > start:
            return text[start:end].strip()
    return text.strip()


def _build_config() -> tuple[Any, str]:
    cfg = load_config(ROOT)
    cfg.reasoning.enabled = False
    # The configured NVIDIA model always emits reasoning tokens in a stream and
    # never reaches the text deltas inside a small budget, so request the full
    # answer in one non-streamed response instead.
    # Observed: with a 24k budget this model spent the whole budget on
    # reasoning tokens and returned zero content; 40k returns a full page.
    try:
        cfg.model.max_output_tokens = max(int(cfg.model.max_output_tokens), 40000)
    except Exception:  # noqa: BLE001 - keep the configured value if it is read-only
        pass
    return cfg, str(getattr(cfg, "model_name", "") or "")


async def _one_attempt(prompt: str, cfg: Any, timeout: float) -> dict[str, Any]:
    """Make one non-streamed completion and return text plus provider metadata."""
    client = LLMClient(cfg)
    started = time.time()
    collected = ""
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None
    try:
        async def consume() -> tuple[str, str | None, dict[str, Any] | None]:
            text = ""
            finish: str | None = None
            tokens: dict[str, Any] | None = None
            async for event in client.chat_completion([{"role": "user", "content": prompt}], stream=False):
                if event.type.value == "error":
                    raise RuntimeError(f"LLM error: {event.error}")
                if event.text_delta and event.text_delta.content:
                    text += event.text_delta.content
                if event.finish_reason:
                    finish = event.finish_reason
                if event.usage is not None:
                    tokens = {
                        "prompt_tokens": event.usage.prompt_tokens,
                        "completion_tokens": event.usage.completion_tokens,
                        "reasoning_tokens": event.usage.reasoning_tokens,
                    }
            return text, finish, tokens

        collected, finish_reason, usage = await asyncio.wait_for(consume(), timeout=timeout)
    finally:
        await client.close()
    return {
        "raw_text": collected,
        "finish_reason": finish_reason,
        "usage": usage,
        "duration_s": round(time.time() - started, 1),
    }


async def generate(case_id: str, timeout: float, attempts: int = 2) -> dict[str, Any]:
    prompt = read_prompt(case_id)
    requires = read_required_markup(case_id)
    cfg, model = _build_config()

    record: dict[str, Any] = {
        "case": case_id,
        "model": model,
        "status": "failed",
        "ok": False,
        "attempts": [],
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "required_markup": list(requires),
    }
    accepted_dir: Path | None = None
    accepted_html = ""

    with CaseLock(LOCK_ROOT, case_id, "generation"):
        for attempt_number in range(1, max(1, attempts) + 1):
            run_id = allocate_run_dir(OUT_ROOT, case_id, "generation").name
            attempt_dir = OUT_ROOT / case_id / "generation" / run_id
            outcome = await _one_attempt(prompt, cfg, timeout)
            html = extract_html(outcome["raw_text"])
            verdict = validate_html(html, finish_reason=outcome["finish_reason"], requires=requires)
            attempt_record = {
                "attempt": attempt_number,
                "generation_id": run_id,
                "dir": str(attempt_dir),
                "duration_s": outcome["duration_s"],
                "raw_chars": len(outcome["raw_text"]),
                "finish_reason": outcome["finish_reason"],
                "usage": outcome["usage"],
                **verdict.to_dict(),
            }
            (attempt_dir / "raw_response.txt").write_text(outcome["raw_text"], encoding="utf-8")
            if verdict.ok:
                # Bytes exactly, so the recorded SHA-256 is the hash of the file
                # on disk (Windows text mode would rewrite newlines).
                (attempt_dir / "generated.html").write_bytes(html.encode("utf-8"))
            write_json_atomic(attempt_dir / "attempt.json", attempt_record)
            record["attempts"].append(attempt_record)
            if verdict.ok:
                accepted_dir = attempt_dir
                accepted_html = html
                record["generation_id"] = run_id
                break
            print(f"attempt {attempt_number} failed: {verdict.status} {verdict.problems}", file=sys.stderr)

    if accepted_dir is None:
        record["problems"] = [
            problem
            for attempt in record["attempts"]
            for problem in attempt["problems"]
        ]
        record["generated_html_written"] = False
        write_json_atomic(OUT_ROOT / case_id / "generation.json", record)
        return record

    out_dir = OUT_ROOT / case_id
    staged = out_dir / "generated.html.tmp"
    staged.write_bytes(accepted_html.encode("utf-8"))
    staged.replace(out_dir / "generated.html")
    latest = record["attempts"][-1]
    record.update(
        {
            "status": "ok",
            "ok": True,
            "html_chars": len(accepted_html),
            "html_sha256": sha256_bytes(accepted_html.encode("utf-8")),
            "html_path": str(out_dir / "generated.html"),
            "raw_path": str(accepted_dir / "raw_response.txt"),
            "attempt_dir": str(accepted_dir),
            "finish_reason": latest["finish_reason"],
            "has_doctype": "<!doctype" in accepted_html.lower(),
            "generated_html_written": True,
        }
    )
    write_json_atomic(out_dir / "generation.json", record)
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument(
        "--attempts",
        type=int,
        default=2,
        help="Generation attempts before the run is declared failed.",
    )
    args = parser.parse_args()
    record = asyncio.run(generate(args.case, args.timeout, args.attempts))
    print(json.dumps(record, indent=2))
    return 0 if record.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
