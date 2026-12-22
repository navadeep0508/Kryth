"""Focused domain routers/facades for ``KrythService``.

These classes keep the public ``KrythService`` interface and protocol v1.0
behaviour unchanged while giving each functional area a stable, independently
testable home.  ``KrythService`` retains ownership of state and delegates
command dispatch to these routers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kryth.bridge.service import KrythService


class DomainRouter:
    """Base class for a domain router bound to a ``KrythService``."""

    def __init__(self, service: "KrythService") -> None:
        self.service = service

    @property
    def s(self) -> "KrythService":
        return self.service


class TurnOrchestrator(DomainRouter):
    """Owns agent turn lifecycle, interruption, and checkpoint rewind commands."""


class MCPRouter(DomainRouter):
    """Owns MCP server management and authentication commands."""


class SkillRouter(DomainRouter):
    """Owns agent skill management commands."""


class SessionRouter(DomainRouter):
    """Owns session, model, provider, workspace, and inspection commands."""


class BrowserRouter(DomainRouter):
    """Owns browser mode/target/extension commands."""
