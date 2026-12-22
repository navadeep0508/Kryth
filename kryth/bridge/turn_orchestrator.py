from __future__ import annotations

from kryth.bridge.domain import DomainRouter


class TurnOrchestrator(DomainRouter):
    """Owns agent turn lifecycle, interruption, and checkpoint rewind commands."""
    pass
