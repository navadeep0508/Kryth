"""Dynamic model-tier and capability adapter.

A model is classified into one of three tiers from *metadata* only:

- an explicit ``model.tier`` in the config, or
- ``model.parameter_billions`` (below 33B -> compact), or
- the effective context window (below 32k -> compact).

The default tier is ``standard``. Nothing here matches on model names, so a
new model slug needs no code change. A user who wants a frontier tier sets
``tier = "frontier"`` in ``[model]``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:  # pragma: no cover - typing only
    from config.config import Config

Tier = Literal["compact", "standard", "frontier"]

COMPACT_CONTEXT_THRESHOLD = 32_000
COMPACT_PARAMETER_THRESHOLD = 33.0

_TIER_POLICY: dict[str, dict[str, Any]] = {
    "compact": {
        "max_multi_write_files": 2,
        "temperature": 0.2,
        "lean_context": True,
        "strict_steps": True,
    },
    "standard": {
        "max_multi_write_files": 3,
        "temperature": 0.3,
        "lean_context": False,
        "strict_steps": False,
    },
    "frontier": {
        "max_multi_write_files": 4,
        "temperature": 0.3,
        "lean_context": False,
        "strict_steps": False,
    },
}


@dataclass(frozen=True)
class ModelCapabilities:
    """What the configured model can be trusted to do in one step."""

    tier: Tier
    max_multi_write_files: int
    temperature: float
    supports_vision: bool
    context_window: int
    lean_context: bool
    strict_steps: bool

    # -- classification ----------------------------------------------------

    @staticmethod
    def classify_tier(
        *,
        context_window: int | None = None,
        parameter_billions: float | None = None,
        explicit_tier: str | None = None,
    ) -> Tier:
        if explicit_tier in _TIER_POLICY:
            return explicit_tier  # type: ignore[return-value]
        if parameter_billions is not None and parameter_billions < COMPACT_PARAMETER_THRESHOLD:
            return "compact"
        if context_window is not None and 0 < context_window < COMPACT_CONTEXT_THRESHOLD:
            return "compact"
        return "standard"

    @classmethod
    def from_metadata(
        cls,
        *,
        tier: str | None = None,
        context_window: int = 0,
        parameter_billions: float | None = None,
        supports_vision: bool | None = None,
    ) -> ModelCapabilities:
        resolved = cls.classify_tier(
            context_window=context_window,
            parameter_billions=parameter_billions,
            explicit_tier=tier,
        )
        policy = _TIER_POLICY[resolved]
        if supports_vision is None:
            # Small local models are usually text-only. A model with an
            # explicit `supports_vision` flag always wins.
            vision = resolved != "compact"
        else:
            vision = bool(supports_vision)
        return cls(
            tier=resolved,
            max_multi_write_files=int(policy["max_multi_write_files"]),
            temperature=float(policy["temperature"]),
            supports_vision=vision,
            context_window=int(context_window or 0),
            lean_context=bool(policy["lean_context"]),
            strict_steps=bool(policy["strict_steps"]),
        )

    @classmethod
    def from_config(cls, config: "Config") -> ModelCapabilities:
        model = getattr(config, "model", None)
        windows: list[int] = []
        effective = getattr(config, "effective_context_window", 0) or 0
        if isinstance(effective, int) and effective > 0:
            windows.append(effective)
        declared = getattr(model, "context_window", 0) or 0
        if isinstance(declared, int) and declared > 0:
            windows.append(declared)
        return cls.from_metadata(
            tier=getattr(model, "tier", None),
            context_window=max(windows) if windows else 0,
            parameter_billions=getattr(model, "parameter_billions", None),
            supports_vision=getattr(model, "supports_vision", None),
        )

    # -- prompt / telemetry helpers ---------------------------------------

    def allows_multi_write_batch(self, file_count: int) -> bool:
        return 1 <= file_count <= self.max_multi_write_files

    @property
    def vision_available(self) -> bool:
        return self.supports_vision

    def describe(self) -> str:
        """One short line for activity logs and telemetry (no secrets)."""
        return (
            f"tier={self.tier} multi_write<={self.max_multi_write_files} "
            f"temperature={self.temperature:g} vision={str(self.supports_vision).lower()}"
        )

    def prompt_directive(self) -> str:
        """Execution discipline the tier gets in the system prompt."""
        if self.tier == "compact":
            return (
                "# Execution Discipline (small model)\n\n"
                "- Take one small step at a time and read each tool result before the next call.\n"
                "- Write at most 2 files per `multi_write` call.\n"
                "- Prefer `read_file` + `edit_file` over rewriting whole files."
            )
        if self.tier == "frontier":
            return (
                "# Execution Discipline\n\n"
                "- Batch related work, and verify each file you changed before you finish.\n"
                "- Write at most 4 files per `multi_write` call."
            )
        return (
            "# Execution Discipline\n\n"
            "- Work in small batches, and verify each file you changed before you finish.\n"
            "- Write at most 3 files per `multi_write` call."
        )


__all__ = [
    "COMPACT_CONTEXT_THRESHOLD",
    "COMPACT_PARAMETER_THRESHOLD",
    "ModelCapabilities",
    "Tier",
]
