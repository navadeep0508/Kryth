"""Tolerant tool-argument parsing.

Small models often wrap JSON in a markdown fence, add a trailing comma, use
Python literals, or emit a sentence before the object. None of that should
crash a turn: the parser repairs what it safely can and reports a structured
error the model can fix on its next turn.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from typing import Any

PARSE_ERROR_KEY = "__kryth_parse_error__"
RAW_ARGUMENTS_KEY = "raw_arguments"

_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_+-]*\s*|\s*```$")
_SMART_QUOTES = {
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
}
_PY_LITERALS = (
    (re.compile(r"\bTrue\b"), "true"),
    (re.compile(r"\bFalse\b"), "false"),
    (re.compile(r"\bNone\b"), "null"),
)
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


@dataclass(frozen=True)
class ToolArgumentParse:
    """Outcome of parsing one tool call's argument string."""

    arguments: dict[str, Any]
    error: str | None = None
    repaired: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None


def _strip_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = _FENCE_RE.sub("", stripped).strip()
    return stripped


def _extract_object(text: str) -> str:
    """Return the outermost ``{...}`` slice, or the original text."""
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


def _repair(text: str) -> str:
    repaired = text
    for source, target in _SMART_QUOTES.items():
        repaired = repaired.replace(source, target)
    repaired = _TRAILING_COMMA_RE.sub(r"\1", repaired)
    for pattern, replacement in _PY_LITERALS:
        repaired = pattern.sub(replacement, repaired)
    return repaired


def _decode(text: str) -> Any:
    """Decode JSON, then relax to Python dict/list literals as a last resort."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return None


def parse_tool_arguments(raw: Any) -> ToolArgumentParse:
    """Parse a tool-call argument payload, repairing common model mistakes."""
    if raw is None:
        return ToolArgumentParse(arguments={})
    if isinstance(raw, dict):
        return ToolArgumentParse(arguments=raw)
    if not isinstance(raw, str):
        return ToolArgumentParse(
            arguments={},
            error=(
                f"Tool arguments must be a JSON object, got {type(raw).__name__}. "
                f"Send one JSON object that matches the tool schema."
            ),
        )

    text = raw.strip().lstrip("\ufeff")
    if not text:
        return ToolArgumentParse(arguments={})

    candidates: list[tuple[str, bool]] = []
    stripped = _strip_fences(text)
    candidates.append((text, False))
    if stripped != text:
        candidates.append((stripped, True))
    extracted = _extract_object(stripped)
    if extracted != stripped:
        candidates.append((extracted, True))

    for candidate, repaired in candidates:
        decoded = _decode(candidate)
        if isinstance(decoded, dict):
            return ToolArgumentParse(arguments=decoded, repaired=repaired)
        if isinstance(decoded, list):
            return ToolArgumentParse(
                arguments={},
                error=(
                    "Tool arguments were a JSON list, not an object. "
                    "Send one JSON object with the tool's named fields."
                ),
            )

    repaired_text = _repair(_extract_object(stripped))
    decoded = _decode(repaired_text)
    if isinstance(decoded, dict):
        return ToolArgumentParse(arguments=decoded, repaired=True)

    preview = text[:200].replace("\n", " ")
    return ToolArgumentParse(
        arguments={
            PARSE_ERROR_KEY: (
                "Tool arguments were not valid JSON. Send exactly one JSON object "
                "that matches the tool schema, with double-quoted keys and no "
                "markdown code fence."
            ),
            RAW_ARGUMENTS_KEY: text[:4000],
        },
        error=(
            "Tool arguments were not valid JSON. Send exactly one JSON object that "
            f"matches the tool schema. Received: {preview}"
        ),
    )


def parse_error_from(arguments: dict[str, Any] | None) -> str | None:
    """Return the structured parse error carried by a parsed argument dict."""
    if not isinstance(arguments, dict):
        return None
    value = arguments.get(PARSE_ERROR_KEY)
    return str(value) if value else None


__all__ = [
    "PARSE_ERROR_KEY",
    "RAW_ARGUMENTS_KEY",
    "ToolArgumentParse",
    "parse_error_from",
    "parse_tool_arguments",
]
