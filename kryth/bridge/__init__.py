"""Structured JSON application service and transport bridge for KRYTH frontends.

Shared by the OpenTUI terminal frontend and the Vulcan Code desktop frontend.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from kryth.bridge.protocol import (
    PROTOCOL_VERSION,
    BridgeEvent,
    CommandRequest,
    make_event,
    parse_command,
)

if TYPE_CHECKING:
    from kryth.bridge.service import KrythService


def __getattr__(name: str) -> Any:
    if name == "KrythService":
        from kryth.bridge.service import KrythService

        return KrythService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "PROTOCOL_VERSION",
    "BridgeEvent",
    "CommandRequest",
    "KrythService",
    "make_event",
    "parse_command",
]
