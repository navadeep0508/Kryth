"""Secret redaction for audit logs and diagnostic output.

KRYTH must never persist unredacted secrets (API keys, bearer tokens,
passwords, cookies, authorization headers) in its logs. This module provides
a single :func:`redact` helper plus a recursive :func:`redact_value` that can
be applied to any value before it is written to an audit or diagnostic log.

The redaction is intentionally conservative: it rewrites the *value* portion of
common secret-bearing patterns while leaving the surrounding structure intact,
so logs remain useful for debugging and security investigations without
exposing credentials.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# A bearer token or similar credential value following an authorization-like
# header. Matches `Authorization: Bearer <token>`, `Authorization: Basic ...`,
# and raw `Authorization: <token>` forms. The value is redacted wholesale so
# the secret never reaches the log.
_AUTH_RE = re.compile(r"(Authorization\s*:\s*)(?:Bearer\s+)?[^\s,\";}]+", re.IGNORECASE)

# Generic `name = value` / `name: value` pairs whose *name* looks like a secret.
_SECRET_KV_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)\s*(?::=|:|=)\s*([^\s,;}]+)",
    re.IGNORECASE,
)
_SECRET_NAMES = frozenset({
    "key", "api_key", "apikey", "secret", "password", "pass", "passwd",
    "pwd", "token", "accesstoken", "access_token", "refreshtoken",
    "refresh_token", "clientsecret", "client_secret", "privatekey",
    "private_key", "signingkey", "signing_key", "sessionid", "session_id",
    "cookie",
})

# Well-known secret prefix/value shapes (Stripe sk-/pk-, GitHub ghp-*, OAuth
# xoxb*/ya29*, Google AIza*, etc.). Redacting these in logs is safe: a false
# positive merely hides a non-secret, while a false negative leaks a secret.
_SECRET_LITERAL_RE = re.compile(
    r"\b(sk[-_]|pk[-_]|ghp[-_]|gho[-_]|ghs[-_]|ghu[-_]|glpat[-_]|"
    r"xoxb[-_]|xoxp[-_]|xoxa[-_]|xoxr[-_]|ya29\.)[A-Za-z0-9_\-]+"
    r"|AIza[0-9A-Za-z_\-]{35,}",
    re.IGNORECASE,
)

_REDACTED = "[REDACTED]"


def _is_secret_name(name: str) -> bool:
    return name.lower() in _SECRET_NAMES


def redact(text: str) -> str:
    """Return *text* with any embedded secrets replaced by ``[REDACTED]``.

    Never raises. Returns the input unchanged when no secret pattern is found.
    """

    if not isinstance(text, str) or not text:
        return text

    result = text
    result = _AUTH_RE.sub(lambda m: m.group(1) + _REDACTED, result)

    def _kv_repl(match: re.Match[str]) -> str:
        name = match.group(1)
        if _is_secret_name(name):
            return f"{name}: {_REDACTED}"
        return match.group(0)

    result = _SECRET_KV_RE.sub(_kv_repl, result)
    result = _SECRET_LITERAL_RE.sub(_REDACTED, result)
    return result


def redact_value(value: Any) -> Any:
    """Recursively redact secrets inside *value* (dict/list/str/other)."""

    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    return value


__all__ = ["redact", "redact_value"]
