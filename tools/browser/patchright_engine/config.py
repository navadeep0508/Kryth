"""Configuration for the Patchright managed browser engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_VIEWPORT = {"width": 1280, "height": 800}


@dataclass
class BrowserConfig:
    """Explicit browser configuration; nothing here touches frontend state."""

    headless: bool = True
    viewport_width: int = 1280
    viewport_height: int = 800
    timeout_ms: int = 15_000
    navigation_timeout_ms: int = 30_000
    user_data_dir: Path | None = None
    downloads_dir: Path | None = None
    # Directories that `upload_files` may read from. Empty means the
    # workspace directory only.
    allowed_upload_roots: list[Path] = field(default_factory=list)
    # Frame streaming limits: bounded queue and throttled capture.
    frame_fps: float = 4.0
    frame_quality: int = 60
    frame_max_queue: int = 2
    locale: str = "en-US"
    executable_path: str | None = None
    channel: str | None = None
    proxy: dict[str, str] | None = None
    extra_args: list[str] = field(default_factory=list)
    # CDP WebSocket URL to connect to an existing browser instance.
    # When set, Patchright connects to this browser instead of launching a new one.
    cdp_ws_url: str | None = None
    # Workspace-scoped Chromium profile and tab metadata persistence.
    state_file: Path | None = None

    @property
    def viewport(self) -> dict[str, int]:
        return {
            "width": max(320, int(self.viewport_width)),
            "height": max(240, int(self.viewport_height)),
        }
