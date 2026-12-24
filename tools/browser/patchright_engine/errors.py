"""Structured errors for the Patchright managed browser engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class BrowserErrorCode:
    INVALID_URL = "browser_invalid_url"
    NAVIGATION_FAILED = "browser_navigation_failed"
    NAVIGATION_TIMEOUT = "browser_navigation_timeout"
    TAB_NOT_FOUND = "browser_tab_not_found"
    NO_ACTIVE_TAB = "browser_no_active_tab"
    ACTION_NOT_ALLOWED = "browser_action_not_allowed"
    ACTION_FAILED = "browser_action_failed"
    ACTION_TIMEOUT = "browser_action_timeout"
    SELECTOR_NOT_FOUND = "browser_selector_not_found"
    ELEMENT_NOT_VISIBLE = "browser_element_not_visible"
    UPLOAD_PATH_NOT_ALLOWED = "browser_upload_path_not_allowed"
    UPLOAD_FILE_NOT_FOUND = "browser_upload_file_not_found"
    UPLOAD_FAILED = "browser_upload_failed"
    DOWNLOAD_FAILED = "browser_download_failed"
    CAPTURE_FAILED = "browser_capture_failed"
    LAUNCH_FAILED = "browser_launch_failed"
    BROWSER_CRASHED = "browser_crashed"
    BROWSER_CLOSED = "browser_closed"
    NOT_LAUNCHED = "browser_not_launched"


@dataclass
class BrowserError(Exception):
    """One error shape for every browser operation.

    Every failure has a code, a human-readable message, the operation name,
    an optional request id and whether retrying may succeed.
    """

    code: str
    message: str
    operation: str = ""
    request_id: str | None = None
    recoverable: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.code,
            "message": self.message,
            "operation": self.operation,
            "request_id": self.request_id,
            "recoverable": self.recoverable,
            "details": dict(self.details),
        }
