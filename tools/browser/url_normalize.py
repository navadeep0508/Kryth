"""URL normalization for browser navigation requests.

The LLM may pass a Markdown link (``[https://www.youtube.com](https://www.youtube.com)``)
instead of a plain URL. This module extracts the real HTTP/HTTPS destination,
rejects empty or malformed values with a typed error, and leaves valid ordinary
URLs byte-for-byte unchanged (only outer whitespace is removed).
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

# [label](destination) or [label](<destination> "title")
_MARKDOWN_LINK_RE = re.compile(
    r"^\[[^\]]*\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\s*\)$"
)
_MD_EMBEDDED_RE = re.compile(
    r"\[[^\]]*\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\s*\)"
)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_KNOWN_NON_HTTP_SCHEMES = (
    "javascript:",
    "data:",
    "vbscript:",
    "file:",
    "about:",
    "blob:",
    "ftp:",
    "mailto:",
    "tel:",
)


class NavigationURLError(ValueError):
    """Typed navigation URL validation failure."""

    def __init__(self, message: str, kind: str = "invalid_url") -> None:
        super().__init__(message)
        self.kind = kind


def _strip_angles(value: str) -> str:
    if value.startswith("<") and value.endswith(">"):
        return value[1:-1].strip()
    return value


def _extract_markdown_destination(text: str) -> str | None:
    """Return the destination of a Markdown link, or None if not a link."""
    match = _MARKDOWN_LINK_RE.match(text)
    if match is None:
        if "](" in text or (text.startswith("[") and text.endswith(")")):
            # Markdown-like but malformed.
            raise NavigationURLError("Invalid URL: malformed Markdown link syntax.")
        return None
    dest = _strip_angles(match.group(1).strip())
    if not dest:
        raise NavigationURLError("Invalid URL: Markdown link has an empty destination.")
    lower = dest.lower()
    if not (lower.startswith("http://") or lower.startswith("https://")):
        raise NavigationURLError(
            "Invalid URL: Markdown link destination must be an http:// or https:// URL."
        )
    return dest


def normalize_navigation_url(raw: Any) -> str:
    """Normalize a navigation URL or raise ``NavigationURLError``.

    - Plain http/https URLs are returned unchanged (only outer whitespace removed).
    - Markdown links are reduced to their http/https destination.
    - Empty input -> ``kind="missing_url"``.
    - Malformed input / unsupported schemes -> ``kind="invalid_url"``.
    """
    if raw is None:
        raise NavigationURLError("URL is empty.", kind="missing_url")
    if not isinstance(raw, str):
        raise NavigationURLError("Invalid URL: URL must be a string.")
    text = raw.strip()
    if not text:
        raise NavigationURLError("URL is empty.", kind="missing_url")

    embedded = _MD_EMBEDDED_RE.search(text) if "](" in text else None
    if embedded is not None:
        if embedded.group(0) != text:
            raise NavigationURLError(
                "Invalid URL: unexpected text around the Markdown link."
            )
        text = _extract_markdown_destination(text) or text
    elif text.startswith("[") and text.endswith(")"):
        text = _extract_markdown_destination(text) or text
    elif text.startswith("<") and text.endswith(">"):
        text = _strip_angles(text)
        if not text:
            raise NavigationURLError("URL is empty.", kind="missing_url")

    if "]" in text or "[" in text:
        raise NavigationURLError("Invalid URL: unexpected bracket in URL.")
    if any(ch.isspace() for ch in text) or any(ord(ch) < 0x20 for ch in text):
        raise NavigationURLError("Invalid URL: URL must not contain whitespace.")

    lower = text.lower()
    scheme = text.split(":", 1)[0].lower() if _SCHEME_RE.match(text) else ""
    if scheme in {"http", "https"}:
        if not lower.startswith(("http://", "https://")):
            raise NavigationURLError(
                "Invalid URL: enter a full http:// or https:// URL."
            )
        try:
            parts = urlsplit(text)
            _ = parts.port  # raises ValueError on an invalid port
        except ValueError as exc:
            raise NavigationURLError(f"Invalid URL: {exc}.") from exc
        if not parts.netloc or not parts.hostname:
            raise NavigationURLError("Invalid URL: missing host.")
        return text
    if scheme and (
        "://" in text or lower.startswith(_KNOWN_NON_HTTP_SCHEMES)
    ):
        raise NavigationURLError(
            f"Invalid URL: unsupported URL scheme '{scheme}'. "
            "Only http:// and https:// URLs are permitted."
        )

    if lower.startswith("//"):
        raise NavigationURLError(
            "Invalid URL: enter a full http:// or https:// URL."
        )
    # Scheme-less host (example.com, example.com:8080/path, localhost:5173).
    # Returned unchanged; the browser runtime adds the http:// scheme.
    if "." in text or lower.startswith("localhost"):
        return text
    raise NavigationURLError(
        "Invalid URL: enter a full http:// or https:// URL."
    )


def sanitize_url_for_log(raw: Any) -> str:
    """Return a log-safe URL (scheme, host, port, path only).

    Query strings, fragments, userinfo and any credentials are dropped so
    tokens in navigation targets never reach logs.
    """
    if not isinstance(raw, str) or not raw.strip():
        return "-"
    text = raw.strip()
    try:
        embedded = _MD_EMBEDDED_RE.search(text) if "](" in text else None
        if embedded is not None:
            text = _strip_angles(embedded.group(1).strip())
        parts = urlsplit(text)
    except ValueError:
        return "<unparseable>"
    if parts.scheme and parts.netloc:
        host = parts.hostname or ""
        try:
            port = parts.port
        except ValueError:
            port = None
        netloc = f"{host}:{port}" if port else host
        path = parts.path or "/"
        return f"{parts.scheme}://{netloc}{path}"[:300]
    if parts.path and not parts.scheme:
        return parts.path.split("?")[0].split("#")[0][:300]
    return "<unparseable>"
