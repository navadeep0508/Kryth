"""Navigation recovery helpers for KRYTH Browser (Phase 6)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlparse


@dataclass
class NavigationAssessment:
    unexpected_redirect: bool = False
    failed_navigation: bool = False
    partial_load: bool = False
    unexpected_domain: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_error_page_url(url: str | None) -> bool:
    """True if the browser landed on a Chromium/Edge/WebView2 internal error URL."""
    lower = (url or "").strip().lower()
    return (
        lower.startswith("chrome-error://")
        or lower.startswith("edge-error://")
        or lower.startswith("about:neterror")
    )


def assess_navigation(
    *,
    expected_url: str | None = None,
    actual_url: str | None = None,
    ready_state: str | None = None,
    previous_url: str | None = None,
) -> NavigationAssessment:
    a = NavigationAssessment()
    if not actual_url:
        a.failed_navigation = True
        a.reason = "No URL available after navigation."
        return a
    if is_error_page_url(actual_url):
        a.failed_navigation = True
        a.reason = f"Navigation landed on browser error page ({actual_url})."
        return a
    # Partial load
    if ready_state and ready_state.lower() not in ("complete", "interactive"):
        a.partial_load = True
        a.reason = f"Page readyState is {ready_state}."
    # Unexpected domain
    if expected_url:
        try:
            exp_host = urlparse(expected_url).netloc
            act_host = urlparse(actual_url).netloc
            if exp_host and act_host and exp_host != act_host:
                a.unexpected_domain = True
                a.reason = f"Domain changed from {exp_host} to {act_host}."
        except Exception:
            pass
    # Unexpected redirect
    if previous_url and actual_url and previous_url != actual_url:
        try:
            if urlparse(previous_url).netloc != urlparse(actual_url).netloc:
                a.unexpected_redirect = True
                if not a.reason:
                    a.reason = "Unexpected redirect detected."
        except Exception:
            pass
    if not a.reason:
        a.reason = "Navigation OK."
    return a


__all__ = ["NavigationAssessment", "assess_navigation", "is_error_page_url"]
