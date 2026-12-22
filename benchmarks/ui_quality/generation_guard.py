"""Decide whether a model output is a usable page before it is written.

A generation is only accepted when it is a complete HTML document with real
page content. Empty output, exhausted output budget, truncated markup and
missing content are failures with a named status, so nothing can be reported
as a successful generation on the strength of a file existing.

Pure functions only: the network call lives in ``generate_case.py``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

# OpenAI-compatible providers report the output budget running out this way.
BUDGET_FINISH_REASONS = frozenset({"length", "max_tokens", "max_output_tokens", "content_filter"})

MIN_HTML_CHARS = 500
MIN_TEXT_CHARS = 200

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
)


@dataclass(frozen=True)
class GenerationVerdict:
    """Result of validating one model output."""

    status: str  # ok | empty | budget-exhausted | truncated | invalid-document | missing-content
    ok: bool
    problems: list[str] = field(default_factory=list)
    html_chars: int = 0
    text_chars: int = 0
    html_sha256: str = ""
    finish_reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "ok": self.ok,
            "problems": list(self.problems),
            "html_chars": self.html_chars,
            "text_chars": self.text_chars,
            "html_sha256": self.html_sha256,
            "finish_reason": self.finish_reason,
        }


def visible_text_length(html: str) -> int:
    """Count the characters a reader would see (tags, script and style removed)."""
    body = _SCRIPT_STYLE_RE.sub(" ", html or "")
    body = _TAG_RE.sub(" ", body)
    return len(" ".join(body.split()))


def _unclosed_tag_count(html: str) -> int:
    """Count block tags opened more often than they are closed."""
    opens = len(re.findall(r"<(div|section|main|article|header|footer|nav|ul|ol|li|table|tr|td|aside|form)\b", html, re.I))
    closes = len(re.findall(r"</(div|section|main|article|header|footer|nav|ul|ol|li|table|tr|td|aside|form)\s*>", html, re.I))
    return max(0, opens - closes)


def validate_html(
    html: str,
    *,
    finish_reason: str | None = None,
    requires: tuple[str, ...] = (),
    min_html_chars: int = MIN_HTML_CHARS,
    min_text_chars: int = MIN_TEXT_CHARS,
) -> GenerationVerdict:
    """Check one model output against the acceptance rules.

    ``requires`` holds literal markers the case needs (for example
    ``"<nav"``); a missing marker fails the generation.
    """
    text = html or ""
    stripped = text.strip()
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""
    text_chars = visible_text_length(stripped)

    if not stripped:
        return GenerationVerdict(
            status="empty",
            ok=False,
            problems=["empty-output: the model returned 0 characters of HTML."],
            html_chars=0,
            text_chars=0,
            html_sha256=digest,
            finish_reason=finish_reason,
        )

    if finish_reason and finish_reason.lower() in BUDGET_FINISH_REASONS:
        return GenerationVerdict(
            status="budget-exhausted",
            ok=False,
            problems=[
                f"output-budget-exhausted: provider finish_reason was {finish_reason!r}; "
                "the document is cut off by the token limit."
            ],
            html_chars=len(stripped),
            text_chars=text_chars,
            html_sha256=digest,
            finish_reason=finish_reason,
        )

    problems: list[str] = []
    lower = stripped.lower()

    if len(stripped) < min_html_chars:
        problems.append(
            f"too-short: {len(stripped)} characters of HTML, less than the {min_html_chars} minimum."
        )

    if "<html" not in lower or "<body" not in lower:
        problems.append(
            "invalid-document: the output has no <html> or no <body> element, so it is not a page."
        )
    if "</html>" not in lower or "</body>" not in lower:
        problems.append(
            "truncated: the document never closes </body></html>."
        )

    unclosed = _unclosed_tag_count(stripped)
    if unclosed > 0:
        problems.append(
            f"truncated: {unclosed} block element(s) are opened more often than closed."
        )

    if text_chars < min_text_chars:
        problems.append(
            f"missing-content: only {text_chars} visible characters, less than the "
            f"{min_text_chars} minimum."
        )

    missing = [marker for marker in requires if marker.lower() not in lower]
    if missing:
        problems.append(f"missing-content: required markup not found: {missing}.")

    if not problems:
        return GenerationVerdict("ok", True, [], len(stripped), text_chars, digest, finish_reason)

    status = "truncated" if any(p.startswith("truncated") for p in problems) else "invalid-document"
    if any(p.startswith("missing-content") for p in problems):
        status = "missing-content"
    return GenerationVerdict(
        status,
        False,
        problems,
        len(stripped),
        text_chars,
        digest,
        finish_reason,
    )


__all__ = [
    "BUDGET_FINISH_REASONS",
    "MIN_HTML_CHARS",
    "MIN_TEXT_CHARS",
    "GenerationVerdict",
    "validate_html",
    "visible_text_length",
]
