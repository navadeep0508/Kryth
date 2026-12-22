"""KRYTH managed browser engine backed by Patchright Chromium."""

from tools.browser.patchright_engine.capture import FrameStreamer, capture_frame, screenshot
from tools.browser.patchright_engine.config import BrowserConfig
from tools.browser.patchright_engine.engine import PatchrightBrowserEngine
from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode
from tools.browser.patchright_engine.lifecycle import BrowserLifecycle
from tools.browser.patchright_engine.tabs import TabManager

__all__ = [
    "BrowserConfig",
    "BrowserError",
    "BrowserErrorCode",
    "BrowserLifecycle",
    "FrameStreamer",
    "PatchrightBrowserEngine",
    "TabManager",
    "capture_frame",
    "screenshot",
]
