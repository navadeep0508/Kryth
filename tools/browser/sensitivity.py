"""Shared classification for critical vs. routine browser actions."""

from __future__ import annotations

from typing import Any

CRITICAL_BROWSER_KEYWORDS: tuple[str, ...] = (
    "purchase",
    "checkout",
    "payment",
    "credit card",
    "card number",
    "cvv",
    "password",
    "passcode",
    "2fa",
    "delete account",
    "remove account",
    "close account",
    "deactivate account",
    "delete permanently",
    "transfer",
    "withdraw",
    "bank account",
    "billing",
    "buy now",
    "pay now",
    "place order",
    "wire",
    "revoke",
    "api key",
    "access token",
    "grant access",
    "sign out",
    "log out",
    "oauth/authorize",
)

_CRITICAL_TEXT_KEYS = (
    "url",
    "selector",
    "text",
    "value",
    "key",
    "target",
    "label",
    "ref",
    "description",
)


def _iter_strings(value: Any, depth: int = 0) -> list[str]:
    if depth > 3 or value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        parts: list[str] = []
        for k, v in value.items():
            if str(k) in _CRITICAL_TEXT_KEYS or k == "params":
                parts.extend(_iter_strings(v, depth + 1))
        return parts
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            parts.extend(_iter_strings(item, depth + 1))
        return parts
    return []


def is_critical_browser_action(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    extra_text: str = "",
) -> bool:
    """Return True when a browser call touches payments, credentials, or destructive state."""
    chunks = [action or "", extra_text or ""]
    if isinstance(params, dict):
        chunks.extend(_iter_strings(params))
    haystack = " ".join(chunk for chunk in chunks if chunk).lower()
    return any(keyword in haystack for keyword in CRITICAL_BROWSER_KEYWORDS)
