"""Structured JSON application service and transport bridge for KRYTH frontends.

Shared by the OpenTUI terminal frontend and the Vulcan Code desktop frontend.
"""

from kryth.bridge.protocol import (
    PROTOCOL_VERSION,
    BridgeEvent,
    CommandRequest,
    make_event,
    parse_command,
)
from kryth.bridge.service import KrythService

__all__ = [
    "PROTOCOL_VERSION",
    "BridgeEvent",
    "CommandRequest",
    "KrythService",
    "make_event",
    "parse_command",
]
