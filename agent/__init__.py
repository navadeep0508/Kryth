"""Agent module for the Kryth AI coding agent."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from agent.events import AgentEvent, AgentEventType

if TYPE_CHECKING:
    from agent.agent import Agent


def __getattr__(name: str) -> Any:
    if name == "Agent":
        from agent.agent import Agent

        return Agent
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ['Agent', 'AgentEvent', 'AgentEventType']