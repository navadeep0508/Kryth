"""Authentication state detection and human-handoff helpers for KRYTH Browser.

This module is the single home for conservative detection of authentication
requirements from structured :class:`BrowserObservation`-style observations. It
does not execute browser actions and does not bypass the permission manager.
It only classifies page state and describes the required human interaction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from tools.browser.interaction_request import InteractionRequestType


class AuthState(str, Enum):
    """Explicit authentication state for a browser page/task."""

    UNKNOWN = "unknown"
    AUTHENTICATED = "authenticated"
    UNAUTHENTICATED = "unauthenticated"
    LOGIN_REQUIRED = "login_required"
    LOGGED_OUT = "logged_out"
    OAUTH_AUTHORIZATION = "oauth_authorization"
    OTP_REQUIRED = "otp_required"
    MFA_REQUIRED = "mfa_required"
    CAPTCHA_REQUIRED = "captcha_required"
    SESSION_EXPIRED = "session_expired"
    AUTH_FAILED = "auth_failed"
    AUTH_COMPLETE = "auth_complete"


# Backwards/alternative names used by callers and tests.
AuthenticationState = AuthState
AuthStatus = AuthState


@dataclass
class AuthenticationAssessment:
    """Result of classifying an observation's authentication state."""

    state: AuthState = AuthState.UNKNOWN
    requires_human: bool = False
    interaction_type: InteractionRequestType | None = None
    confidence: float = 0.0
    reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def request_type(self) -> InteractionRequestType | None:
        return self.interaction_type

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "requires_human": self.requires_human,
            "interaction_type": (self.interaction_type.value if self.interaction_type else None),
            "confidence": self.confidence,
            "reason": self.reason,
            "details": dict(self.details),
        }


# ---------------------------------------------------------------------------
# Keyword sets (conservative: require strong signals)
# ---------------------------------------------------------------------------

_CAPTCHA_KEYWORDS = (
    "captcha", "recaptcha", "hcaptcha", "turnstile", "i'm not a robot",
    "i am not a robot", "verify you are human", "are you a robot",
    "bot check", "anti-bot", "security check", "prove you're human",
)

_OTP_KEYWORDS = (
    "one-time password", "one time password", "verification code",
    "enter the code", "enter code", "security code", "otp", "passcode",
    "6-digit", "6 digit", "sms code", "email code", "authenticator code",
)

_MFA_KEYWORDS = (
    "two-factor", "2fa", "two factor", "multi-factor", "mfa",
    "authenticator app", "security key", "verification step",
    "additional verification", "second factor",
)

_OAUTH_KEYWORDS = (
    "is requesting access", "requests access", "authorize", "authorization",
    "grant access", "permissions", "scopes", "oauth", "consent",
    "allow this application", "allow access",
)

_LOGIN_KEYWORDS = (
    "sign in", "log in", "login", "sign-in", "log-in",
)

_LOGGED_OUT_KEYWORDS = (
    "you are not signed in", "not signed in", "please sign in",
    "please log in", "sign in to continue", "log in to continue",
    "you must be logged in", "authentication required",
)

_SESSION_EXPIRED_KEYWORDS = (
    "session expired", "session timed out", "session has expired",
    "please sign in again", "please log in again", "reauthenticate",
    "re-authenticate",
)

_AUTH_FAILED_KEYWORDS = (
    "incorrect password", "invalid credentials", "login failed",
    "authentication failed", "sign in failed", "wrong password",
    "invalid username", "invalid email or password", "access denied",
)

_AUTH_COMPLETE_KEYWORDS = (
    "signed in as", "welcome back", "you are signed in",
    "successfully signed in", "logged in as",
)


def _collect_text(observation: Any) -> str:
    """Gather a single lowercased text blob from an observation dict/object."""
    if observation is None:
        return ""
    if isinstance(observation, dict):
        parts: list[str] = []
        for key in ("title", "url", "text", "snapshot", "vom", "html"):
            v = observation.get(key)
            if isinstance(v, str):
                parts.append(v)
        for key in ("headings", "landmarks", "console_errors"):
            v = observation.get(key)
            if isinstance(v, list):
                parts.extend(str(x) for x in v)
        # elements labels
        elems = observation.get("elements")
        if isinstance(elems, list):
            for e in elems:
                if isinstance(e, dict):
                    for k in ("label", "placeholder", "name", "tag", "role", "type", "type_attr", "href"):
                        v = e.get(k)
                        if isinstance(v, str):
                            parts.append(v)
        # nested browser_result
        br = observation.get("browser_result")
        if isinstance(br, dict):
            parts.append(_collect_text(br))
        return " ".join(parts).lower()
    # object-like
    try:
        d = observation.to_dict() if hasattr(observation, "to_dict") else None
    except Exception:
        d = None
    if isinstance(d, dict):
        return _collect_text(d)
    return str(observation).lower()


def _has_password_field(observation: Any) -> bool:
    elems = None
    if isinstance(observation, dict):
        elems = observation.get("elements")
        br = observation.get("browser_result")
        if not isinstance(elems, list) and isinstance(br, dict):
            elems = br.get("elements")
    if not isinstance(elems, list):
        return False
    for e in elems:
        if not isinstance(e, dict):
            continue
        t = str(e.get("type") or e.get("type_attr") or "").lower()
        tag = str(e.get("tag") or "").lower()
        if t == "password":
            return True
        if tag in ("input",) and t in ("password",):
            return True
    return False


def _url(observation: Any) -> str:
    if isinstance(observation, dict):
        url = observation.get("url")
        br = observation.get("browser_result")
        if not url and isinstance(br, dict):
            url = br.get("url")
        return str(url or "").lower()
    if hasattr(observation, "url"):
        return str(getattr(observation, "url") or "").lower()
    return ""


def detect_authentication(observation: Any) -> AuthenticationAssessment:
    """Classify the authentication state of *observation* (conservative)."""
    text = _collect_text(observation)
    url = _url(observation)
    details: dict[str, Any] = {}

    # CAPTCHA — strong, explicit signals only.
    if any(k in text for k in _CAPTCHA_KEYWORDS) or "captcha" in url:
        # avoid matching ordinary pages that merely mention "captcha" in footer?
        # Require one of the stronger phrases OR url signal.
        strong = any(k in text for k in ("recaptcha", "hcaptcha", "turnstile", "i'm not a robot",
                                          "i am not a robot", "verify you are human", "are you a robot",
                                          "bot check", "security check"))
        if strong or "captcha" in url:
            return AuthenticationAssessment(
                state=AuthState.CAPTCHA_REQUIRED,
                requires_human=True,
                interaction_type=InteractionRequestType.CAPTCHA,
                confidence=0.9,
                reason="CAPTCHA challenge detected.",
                details=details,
            )

    # Session expired — check before generic login.
    if any(k in text for k in _SESSION_EXPIRED_KEYWORDS):
        return AuthenticationAssessment(
            state=AuthState.SESSION_EXPIRED,
            requires_human=True,
            interaction_type=InteractionRequestType.MANUAL_BROWSER_INTERACTION,
            confidence=0.85,
            reason="Session expiration detected.",
            details=details,
        )

    # Auth failure.
    if any(k in text for k in _AUTH_FAILED_KEYWORDS):
        return AuthenticationAssessment(
            state=AuthState.AUTH_FAILED,
            requires_human=True,
            interaction_type=InteractionRequestType.CLARIFICATION,
            confidence=0.8,
            reason="Authentication failure detected.",
            details=details,
        )

    # OTP.
    if any(k in text for k in _OTP_KEYWORDS):
        # require a code-entry context: an input present or "code" phrasing
        if "code" in text or "otp" in text or "passcode" in text:
            return AuthenticationAssessment(
                state=AuthState.OTP_REQUIRED,
                requires_human=True,
                interaction_type=InteractionRequestType.OTP,
                confidence=0.85,
                reason="OTP verification required.",
                details=details,
            )

    # MFA.
    if any(k in text for k in _MFA_KEYWORDS):
        return AuthenticationAssessment(
            state=AuthState.MFA_REQUIRED,
            requires_human=True,
            interaction_type=InteractionRequestType.MFA,
            confidence=0.85,
            reason="Multi-factor authentication challenge detected.",
            details=details,
        )

    # OAuth authorization.
    oauth_url = any(t in url for t in ("oauth", "authorize", "consent", "auth?"))
    oauth_text = any(k in text for k in _OAUTH_KEYWORDS)
    oauth_buttons = ("allow" in text and "deny" in text) or ("authorize" in text and "cancel" in text)
    if oauth_url or (oauth_text and oauth_buttons):
        # avoid matching ordinary login pages
        if "password" not in text or "is requesting access" in text or "requests access" in text or oauth_url:
            return AuthenticationAssessment(
                state=AuthState.OAUTH_AUTHORIZATION,
                requires_human=True,
                interaction_type=InteractionRequestType.GOOGLE_AUTHORIZATION,
                confidence=0.8,
                reason="OAuth authorization screen detected.",
                details=details,
            )

    # Login required / logged out.
    has_pw = _has_password_field(observation)
    login_text = any(k in text for k in _LOGIN_KEYWORDS)
    logged_out = any(k in text for k in _LOGGED_OUT_KEYWORDS)
    if has_pw and (login_text or logged_out):
        return AuthenticationAssessment(
            state=AuthState.LOGIN_REQUIRED,
            requires_human=True,
            interaction_type=InteractionRequestType.MANUAL_BROWSER_INTERACTION,
            confidence=0.9,
            reason="Login form detected.",
            details=details,
        )
    if logged_out:
        return AuthenticationAssessment(
            state=AuthState.LOGGED_OUT,
            requires_human=True,
            interaction_type=InteractionRequestType.MANUAL_BROWSER_INTERACTION,
            confidence=0.75,
            reason="Logged-out session detected.",
            details=details,
        )
    if login_text and ("password" in text or "username" in text or "email" in text):
        # Could be a login page even without detected password field.
        if "sign in" in text or "log in" in text:
            return AuthenticationAssessment(
                state=AuthState.LOGIN_REQUIRED,
                requires_human=True,
                interaction_type=InteractionRequestType.MANUAL_BROWSER_INTERACTION,
                confidence=0.7,
                reason="Login page detected.",
                details=details,
            )

    # Auth complete.
    if any(k in text for k in _AUTH_COMPLETE_KEYWORDS):
        return AuthenticationAssessment(
            state=AuthState.AUTH_COMPLETE,
            requires_human=False,
            interaction_type=None,
            confidence=0.7,
            reason="Authentication completion detected.",
            details=details,
        )

    # Default: if no login indicators and page has content, assume authenticated.
    # But be conservative: only claim authenticated if there was no login-ish text.
    if not login_text and not logged_out and not has_pw:
        return AuthenticationAssessment(
            state=AuthState.AUTHENTICATED,
            requires_human=False,
            interaction_type=None,
            confidence=0.5,
            reason="No authentication challenge detected.",
            details=details,
        )

    return AuthenticationAssessment(
        state=AuthState.UNKNOWN,
        requires_human=False,
        interaction_type=None,
        confidence=0.3,
        reason="Authentication state unknown.",
        details=details,
    )


def is_login_required(observation: Any) -> bool:
    return detect_authentication(observation).state in (AuthState.LOGIN_REQUIRED, AuthState.LOGGED_OUT)


def is_oauth(observation: Any) -> bool:
    return detect_authentication(observation).state == AuthState.OAUTH_AUTHORIZATION


def is_otp(observation: Any) -> bool:
    return detect_authentication(observation).state == AuthState.OTP_REQUIRED


def is_mfa(observation: Any) -> bool:
    return detect_authentication(observation).state == AuthState.MFA_REQUIRED


def is_captcha(observation: Any) -> bool:
    return detect_authentication(observation).state == AuthState.CAPTCHA_REQUIRED


def is_session_expired(observation: Any) -> bool:
    return detect_authentication(observation).state == AuthState.SESSION_EXPIRED


# Aliases expected by various callers/tests.
detect_auth_state = detect_authentication
detect_authentication_state = detect_authentication
classify_authentication = detect_authentication
classify_auth = detect_authentication


# Secret redaction helper (used by checkpoints/logging).
_SENSITIVE_KEYS = frozenset({
    "password", "passwd", "otp", "otp_code", "code", "token", "access_token",
    "refresh_token", "secret", "api_key", "apikey", "bearer", "cookie",
    "cvv", "cvc", "card", "pan",
})


def redact_sensitive(obj: Any) -> Any:
    """Recursively redact secret-like values from a payload."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).lower() in _SENSITIVE_KEYS or str(k).lower().endswith("_secret"):
                out[k] = "[redacted]"
            else:
                out[k] = redact_sensitive(v)
        return out
    if isinstance(obj, list):
        return [redact_sensitive(x) for x in obj]
    if isinstance(obj, tuple):
        return [redact_sensitive(x) for x in obj]
    return obj


def scrub_secrets(obj: Any) -> Any:
    return redact_sensitive(obj)


__all__ = [
    "AuthState",
    "AuthenticationState",
    "AuthStatus",
    "AuthenticationAssessment",
    "detect_authentication",
    "detect_auth_state",
    "detect_authentication_state",
    "classify_authentication",
    "classify_auth",
    "is_login_required",
    "is_oauth",
    "is_otp",
    "is_mfa",
    "is_captcha",
    "is_session_expired",
    "redact_sensitive",
    "scrub_secrets",
]
