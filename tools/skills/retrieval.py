"""Intent-aware skill retrieval for KRYTH's Open Agent Skills system.

Improves on the legacy keyword-substring `skill_search` by scoring each
installed skill against the user's natural-language request using:

* skill ``name`` and ``description`` frontmatter fields
* ``activation-triggers`` metadata (domain-specific cue phrases)
* ``design-role`` metadata (the orchestration role the skill plays)
* synonym expansion for common design / engineering terms
* stopword removal + tokenization for multi-word phrase support

Results are ranked by relevance and each match carries a human-readable
explanation of *why* the skill was selected.  Only lightweight frontmatter
metadata is read — full skill bodies are never loaded during discovery.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from config.config import Config
from tools.skills.loader import SkillLoader, SkillMetadata

__all__ = [
    "SkillMatch",
    "skill_retrieval",
    "rank_skills",
    "explain_match",
]


# ── Stopwords ──────────────────────────────────────────────────────────
# Common English function words that carry little retrieval signal.
_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by",
    "can", "could", "do", "does", "did", "for", "from", "have", "has",
    "had", "he", "her", "hers", "him", "his", "i", "if", "in", "into",
    "is", "it", "its", "may", "me", "might", "my", "no", "not", "of",
    "on", "or", "our", "ours", "out", "over", "please", "should", "so",
    "that", "the", "their", "theirs", "them", "then", "there", "these",
    "they", "this", "those", "to", "us", "was", "we", "were", "will",
    "with", "would", "you", "your", "yours",
})

# ── Synonym expansion ──────────────────────────────────────────────────
# Maps a user-facing term to a set of related retrieval cues.  This lets a
# request like "make it look premium" surface `taste` and `impeccable`
# even though neither skill's description necessarily contains "premium".
_SYNONYMS: dict[str, frozenset[str]] = {
    "ui": frozenset({"interface", "user-interface", "frontend", "frontend-design"}),
    "ux": frozenset({"user-experience", "usability", "accessibility"}),
    "design": frozenset({"visual", "layout", "typography", "color", "style", "aesthetic"}),
    "premium": frozenset({"polish", "refine", "impeccable", "taste", "professional", "craft"}),
    "polish": frozenset({"premium", "refine", "impeccable", "craft", "consistency"}),
    "refine": frozenset({"polish", "impeccable", "consistency", "hierarchy"}),
    "animation": frozenset({"motion", "transition", "micro-interaction", "spring", "gesture"}),
    "motion": frozenset({"animation", "transition", "micro-interaction", "spring", "gesture"}),
    "interaction": frozenset({"hover", "press", "click", "drag", "gesture", "touch", "micro-interaction"}),
    "redesign": frozenset({"revamp", "overhaul", "restyle", "reskin", "rebuild"}),
    "settings": frozenset({"preferences", "configuration", "options", "control-panel"}),
    "dashboard": frozenset({"analytics", "admin", "panel", "overview"}),
    "component": frozenset({"shadcn", "button", "card", "dialog", "ui-library", "component-library"}),
    "accessibility": frozenset({"a11y", "contrast", "keyboard", "screen-reader", "aria", "focus"}),
    "typography": frozenset({"font", "type", "text", "heading", "body-copy", "leading", "tracking"}),
    "audit": frozenset({"review", "regression", "compliance", "inspect", "check"}),
    "landing-page": frozenset({"hero", "marketing", "homepage", "frontpage"}),
    "desktop": frozenset({"window", "panel", "toolbar", "sidebar", "rail", "native"}),
    "smooth": frozenset({"spring", "ease", "interruptible", "fluid", "velocity"}),
    "flow": frozenset({"spring", "ease", "interruptible", "fluid", "gesture", "drag"}),
}


def _tokenize(text: str) -> list[str]:
    """Lowercase, split on non-alphanumerics, drop stopwords and short tokens."""
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [t for t in tokens if t not in _STOPWORDS and len(t) >= 2]


def _expand_query(tokens: Iterable[str]) -> list[str]:
    """Return query tokens plus their synonym expansions (deduped, ordered).

    Also includes the singular stem of tokens ending in ``s`` so that plural
    forms (e.g. ``animations``) match the singular synonym keys (``animation``).
    """
    expanded: list[str] = []
    seen: set[str] = set()

    def _add(token: str) -> None:
        if token in seen or not token:
            return
        seen.add(token)
        expanded.append(token)
        for syn in _SYNONYMS.get(token, frozenset()):
            if syn not in seen:
                seen.add(syn)
                expanded.append(syn)

    for token in tokens:
        _add(token)
        # Plural stem: strip a trailing ``s`` so "animations" → "animation".
        if len(token) > 3 and token.endswith("s"):
            _add(token[:-1])

    return expanded


def _field_tokens(meta: SkillMetadata, field: str) -> frozenset[str]:
    """Extract the searchable tokens for a single skill metadata field."""
    if field == "name":
        raw = meta.name
    elif field == "description":
        raw = meta.description or ""
    elif field == "design-role":
        raw = (meta.metadata or {}).get("design-role", "")
    elif field == "activation-triggers":
        raw = (meta.metadata or {}).get("activation-triggers", "")
    elif field == "author":
        raw = (meta.metadata or {}).get("author", "")
    else:
        raw = str(getattr(meta, field, "") or "")
    return frozenset(_tokenize(raw))


# Per-field retrieval weights.  Name and activation-triggers carry the most
# signal because they are short, intentional, human-written labels.
_FIELD_WEIGHTS: dict[str, float] = {
    "name": 4.0,
    "activation-triggers": 3.5,
    "design-role": 2.5,
    "description": 2.0,
    "author": 1.0,
}


@dataclass(frozen=True)
class SkillMatch:
    """A single skill match with relevance score and match explanation."""

    meta: SkillMetadata
    score: float
    matches: dict[str, list[str]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.meta.name

    @property
    def description(self) -> str:
        return self.meta.description or ""

    @property
    def scope(self) -> str:
        return self.meta.scope

    @property
    def license(self) -> str | None:
        return self.meta.license

    @property
    def enabled(self) -> bool:
        return self.meta.enabled

    def to_dict(self, *, include_explanation: bool = True) -> dict[str, object]:
        data: dict[str, object] = {
            "name": self.meta.name,
            "description": self.meta.description,
            "scope": self.meta.scope,
            "license": self.meta.license,
            "compatibility": self.meta.compatibility,
            "allowed_tools": list(self.meta.allowed_tools),
            "enabled": self.meta.enabled,
            "score": round(self.score, 2),
            "relevance": round(self.score, 1),
        }
        if include_explanation:
            data["explanation"] = explain_match(self)
        if self.meta.metadata:
            data["metadata"] = dict(self.meta.metadata)
        return data


def explain_match(match: SkillMatch) -> str:
    """Build a one-sentence explanation of why this skill matched."""
    if not match.matches:
        return f"Indexed skill '{match.name}' ({match.scope})."
    parts: list[str] = []
    field_labels = {
        "name": "name",
        "activation-triggers": "activation triggers",
        "design-role": "design role",
        "description": "description",
        "author": "author",
    }
    for field, terms in match.matches.items():
        label = field_labels.get(field, field)
        parts.append(f"{label} ({', '.join(terms)})")
    if not parts:
        return f"Indexed skill '{match.name}' ({match.scope})."
    return f"'{match.name}' matched on: {'; '.join(parts)}."


def score_skill(query_tokens: list[str], meta: SkillMetadata) -> tuple[float, dict[str, list[str]]]:
    """Score a single skill against expanded query tokens.

    Returns ``(score, matches)`` where ``matches`` maps field name -> list of
    matched query terms.  A score of ``0.0`` means no match.
    """
    if not query_tokens:
        return 0.0, {}

    query_set = frozenset(query_tokens)
    matches: dict[str, list[str]] = {}
    score = 0.0

    for field, weight in _FIELD_WEIGHTS.items():
        field_tokens = _field_tokens(meta, field)
        if not field_tokens:
            continue
        overlap = query_set & field_tokens
        if not overlap:
            continue
        # Reward both the number of matched terms and the field weight.
        matches[field] = sorted(overlap)
        score += weight * len(overlap)

    # Small bonus when multiple distinct fields agree (stronger signal).
    if len(matches) >= 2:
        score *= 1.25

    return score, matches


def rank_skills(
    query: str,
    loader: SkillLoader,
    *,
    min_score: float = 0.0,
    max_results: int | None = None,
    include_disabled: bool = False,
) -> list[SkillMatch]:
    """Return skills matching *query*, ranked by relevance.

    Only frontmatter metadata is read — full skill bodies are never loaded.
    """
    tokens = _expand_query(_tokenize(query))
    if not tokens:
        # Empty query: return all enabled skills in index order (precedence).
        return [
            SkillMatch(meta=m, score=0.0)
            for m in loader.list_skills(include_disabled=include_disabled)
        ][:max_results]

    scored: list[SkillMatch] = []
    for meta in loader.list_skills(include_disabled=include_disabled):
        score, matches = score_skill(tokens, meta)
        if score >= min_score:
            scored.append(SkillMatch(meta=meta, score=score, matches=matches))

    scored.sort(key=lambda m: (-m.score, m.name))
    if max_results is not None:
        scored = scored[:max_results]
    return scored


def skill_retrieval(
    query: str,
    config: Config,
    *,
    min_score: float = 0.0,
    max_results: int | None = None,
    include_disabled: bool = False,
) -> list[SkillMatch]:
    """Convenience: build a loader and rank skills for *query*."""
    loader = SkillLoader(config)
    return rank_skills(
        query,
        loader,
        min_score=min_score,
        max_results=max_results,
        include_disabled=include_disabled,
    )
