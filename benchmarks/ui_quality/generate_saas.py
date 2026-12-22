"""Generate the SaaS landing page HTML using KRYTH's LLM client.

This is part of KRYTH's normal agent pipeline infrastructure: it uses
KRYTH's config loader, provider system, and LLMClient to produce the
website source code. The generated HTML is saved for real-browser capture.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.loader import load_config
from client.llm_client import LLMClient
from client.response import StreamEvent, StreamEventType

SAAS_PROMPT = """Build a premium SaaS landing page for a fictional developer-tools product called "KRYTH Deploy".

Requirements:
- Distinctive visual identity (not a generic AI template): a cohesive color system, intentional typography, and a memorable hero.
- Strong typography hierarchy: H1 hero, section headings, body, small caps/metadata.
- Professional hero composition: headline, subheadline, primary CTA, and a live product preview (a browser window or dashboard mock) without relying on stock-photo clichés.
- Thoughtful product presentation: a features section with 3-4 items, each with an icon, heading, and short description; avoid the "three identical cards" trope.
- Excellent spacing and responsive layouts: a 4px spacing grid, consistent vertical rhythm, and layouts that reflow cleanly at 1440x900 (desktop), 768x1024 (tablet), and 390x844 (mobile).
- Semantic HTML5 + CSS (single self-contained HTML file is acceptable). No JavaScript framework required.

Success is judged by concrete visual findings (contrast, typography scale, spacing grid, alignment, responsive behavior), not an overall score.

Output ONLY the complete HTML file, wrapped in ```html fences. No other text before or after."""


async def generate_html() -> str:
    cfg = load_config(ROOT)
    # Disable reasoning to get plain text output (reasoning mode consumes tokens without emitting text_delta)
    cfg.reasoning.enabled = False
    client = LLMClient(cfg)

    collected = ""
    async for event in client.chat_completion(
        [{"role": "user", "content": SAAS_PROMPT}],
        stream=True,
    ):
        if event.type.value == "error":
            raise RuntimeError(f"LLM error: {event.error}")
        if event.text_delta and event.text_delta.content:
            collected += event.text_delta.content

    await client.close()
    return collected


def extract_html(text: str) -> str:
    """Extract HTML from ```html fences."""
    start = text.find("```html")
    if start == -1:
        start = text.find("```")
    if start != -1:
        start = text.find("\n", start) + 1
        end = text.rfind("```")
        if end != -1 and end > start:
            return text[start:end].strip()
    # Fallback: return as-is
    return text.strip()


async def main():
    html_dir = ROOT / "benchmarks" / "ui_quality" / "baseline"
    html_dir.mkdir(parents=True, exist_ok=True)

    print("Generating SaaS landing page HTML via KRYTH LLM client...")
    raw = await generate_html()
    html = extract_html(raw)

    out_path = html_dir / "saas_landing.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Saved HTML to {out_path} ({len(html)} bytes)")

    # Verify it's valid HTML
    if "<html" not in html.lower() and "<!doctype" not in html.lower():
        print("WARNING: Output may not be a complete HTML document")
    else:
        print("Output appears to be a valid HTML document")


if __name__ == "__main__":
    asyncio.run(main())
