"""Skill orchestration: coordinated combinations of design skills for common tasks.

Maps a high-level intent to an ordered, de-duplicated set of skill names plus
guidance on how the skills should cooperate (who leads, who refines, what to
avoid).  Used by agents to activate the right skills together — never every
skill in one conversation — and to resolve conflicting design instructions.

Each combination is:

    {
        "skills": [...],            # ordered skill names (lead first)
        "lead": "...",              # skill that owns overall direction
        "refiners": [...],          # skills that polish within the lead's direction
        "reviewers": [...],         # skills that audit / review the result
        "avoid_conflict_with": [...],# skills that should NOT be active together
        "when": "...",              # human-readable trigger description
        "guidance": "...",          # coordination instructions for the agent
    }
"""

from __future__ import annotations

from typing import Iterable

from tools.skills.retrieval import _tokenize

__all__ = [
    "ORCHESTRATIONS",
    "orchestrate",
    "skill_combination_for",
]


# ── Skill combinations ─────────────────────────────────────────────────
# Order matters: the lead skill runs first and sets the direction; refiners
# polish within it; reviewers audit afterward.  Conflicts prevent two skills
# with competing opinions from both generating design systems.
ORCHESTRATIONS: dict[str, dict[str, object]] = {
    "full-application-redesign": {
        "skills": ["frontend-design", "taste", "impeccable", "ui-ux-pro-max"],
        "lead": "frontend-design",
        "refiners": ["taste", "impeccable"],
        "reviewers": ["ui-ux-pro-max", "web-design-guidelines"],
        "avoid_conflict_with": [],
        "when": (
            "redesign the application, rebuild the UI, create a new surface, "
            "build a dashboard, redesign settings, build a landing page"
        ),
        "guidance": (
            "Frontend Design sets the art direction and token plan. Taste makes "
            "the visual calls (palette, composition, copy voice). Impeccable owns "
            "consistency and polish. UI/UX Pro Max audits accessibility and "
            "responsive behavior. Web Interface Guidelines gives the final "
            "implementation-compliance review. One skill sets the direction; the "
            "others refine within it — never competing design systems."
        ),
    },
    "animation-task": {
        "skills": ["animation-opportunities", "emil-design", "apple-design"],
        "lead": "animation-opportunities",
        "refiners": ["emil-design", "apple-design"],
        "reviewers": ["impeccable"],
        "avoid_conflict_with": [],
        "when": (
            "add animation, add motion, make it feel alive, smooth interactions, "
            "micro-interactions, transitions, springs, gestures, drag, swipe"
        ),
        "guidance": (
            "Animation Opportunities finds where motion helps (and where it "
            "doesn't). Emil Design polishes press/hover/popover/tooltip states and "
            "transition curves. Apple Design adds fluid springs, gesture handling, "
            "and reduced-motion support. All motion extends tokens.css curves — no "
            "parallel motion system. Never animate keyboard-initiated actions."
        ),
    },
    "component-implementation": {
        "skills": ["shadcn-ui", "frontend-design", "web-design-guidelines"],
        "lead": "shadcn-ui",
        "refiners": ["frontend-design"],
        "reviewers": ["web-design-guidelines", "impeccable"],
        "avoid_conflict_with": [],
        "when": (
            "add a component, build a form, implement a dialog, create a settings "
            "page with tabs, compose UI, shadcn, component architecture"
        ),
        "guidance": (
            "shadcn/ui selects and composes accessible components. Frontend Design "
            "applies the visual direction within tokens.css. Web Interface "
            "Guidelines reviews the implementation for accessibility, focus states, "
            "forms, and anti-patterns. Use existing components first — compose, "
            "don't reinvent. Semantic colors only, never raw values."
        ),
    },
    "interface-audit": {
        "skills": ["interface-review", "impeccable", "ui-ux-pro-max"],
        "lead": "interface-review",
        "refiners": ["impeccable"],
        "reviewers": ["ui-ux-pro-max", "web-design-guidelines"],
        "avoid_conflict_with": [],
        "when": (
            "review a pull request, audit a diff, interface regression, changed UI, "
            "accessibility audit, compliance review"
        ),
        "guidance": (
            "Interface Review owns scope: resolves the change target, reads both "
            "sides of the diff, classifies findings (Introduced / Regression / "
            "Pre-existing). Impeccable provides domain polish review. UI/UX Pro Max "
            "audits accessibility and responsive behavior. Web Interface Guidelines "
            "gives file:line compliance findings. Read-only — never mutates the "
            "working tree."
        ),
    },
    "premium-visual-direction": {
        "skills": ["taste", "frontend-design", "impeccable"],
        "lead": "taste",
        "refiners": ["impeccable", "frontend-design"],
        "reviewers": ["ui-ux-pro-max"],
        "avoid_conflict_with": [],
        "when": (
            "make it look premium, anti-template, visual direction, 'make it look "
            "good', distinctive interface, aesthetic decisions"
        ),
        "guidance": (
            "Taste owns visual decisions (palette, composition, copy voice, anti-"
            "slop). Frontend Design sets the art direction if one isn't already "
            "defined. Impeccable polishes for consistency. No generic AI dashboard "
            "layouts, no violet/lavender in KRYTH's own design, no random colors."
        ),
    },
    "accessibility-review": {
        "skills": ["web-design-guidelines", "ui-ux-pro-max", "impeccable"],
        "lead": "web-design-guidelines",
        "refiners": ["ui-ux-pro-max"],
        "reviewers": ["impeccable"],
        "avoid_conflict_with": [],
        "when": (
            "accessibility, a11y, contrast, keyboard, focus, screen reader, aria, "
            "WCAG, compliance"
        ),
        "guidance": (
            "Web Interface Guidelines gives file:line accessibility findings. "
            "UI/UX Pro Max audits component accessibility and responsive behavior. "
            "Impeccable reviews focus states, semantics, and reduced-motion support."
        ),
    },
    "typography-layout": {
        "skills": ["impeccable", "frontend-design", "web-design-guidelines"],
        "lead": "impeccable",
        "refiners": ["frontend-design"],
        "reviewers": ["web-design-guidelines"],
        "avoid_conflict_with": [],
        "when": (
            "improve typography, fix spacing, layout rhythm, heading scale, visual "
            "hierarchy"
        ),
        "guidance": (
            "Impeccable owns typography, hierarchy, and layout. Frontend Design "
            "applies the art direction. Web Interface Guidelines checks text-wrap, "
            "numeric fonts, and content handling. All values map to tokens.css."
        ),
    },
}


def orchestrate(intent: str) -> dict[str, object] | None:
    """Return the orchestration combo for *intent*, or ``None`` if unknown.

    Matches the intent against each combination's ``when`` trigger phrases
    using token overlap (case-insensitive), so multi-word phrases and partial
    matches work reliably instead of relying on exact substrings.
    """
    needle = frozenset(_tokenize(intent))
    if not needle:
        return None

    best: dict[str, object] | None = None
    best_overlap = 0
    for combo in ORCHESTRATIONS.values():
        when_tokens = frozenset(_tokenize(str(combo.get("when", ""))))
        overlap = len(needle & when_tokens)
        if overlap > best_overlap:
            best_overlap = overlap
            best = combo
    # Require at least two overlapping tokens so a single common word (e.g.
    # "fix") doesn't spuriously trigger an orchestration combination.
    return best if best_overlap >= 2 else None


def development_combination(task_description: str) -> dict[str, object] | None:
    """Map an engineering task onto a development skill combination.

    Development profiles live in `tools.skills.activation` (they must resolve
    against installed skills, and the same table renders the system-prompt
    activation guide). Returning them in the orchestration shape keeps one entry
    point — `skill_combination_for` — for both design and development work.
    """

    from tools.skills.activation import TASK_PROFILES, match_profiles

    profiles = match_profiles(task_description, limit=2)
    if not profiles or profiles[0].key == "general-development":
        return None
    skills = dedupe_skills(name for profile in profiles for name in profile.skills)
    return {
        "skills": skills,
        "lead": skills[0] if skills else None,
        "refiners": skills[1:-1],
        "reviewers": [skills[-1]] if len(skills) > 1 else [],
        "avoid_conflict_with": [],
        "when": task_description,
        "guidance": " ".join(profile.summary for profile in profiles if profile.summary),
        "profiles": [profile.key for profile in profiles],
    }


def skill_combination_for(task_description: str) -> dict[str, object]:
    """Convenience: return the orchestration combo for a task description.

    Design intents use `ORCHESTRATIONS`; engineering intents fall back to the
    development profiles; anything else gets a single-skill suggestion.
    """
    combo = orchestrate(task_description)
    if combo is None:
        combo = development_combination(task_description)
    if combo is None:
        return {
            "skills": [],
            "lead": None,
            "refiners": [],
            "reviewers": [],
            "avoid_conflict_with": [],
            "when": task_description,
            "guidance": (
                "No predefined combination matches. Use `skill_search` to find "
                "relevant skills, then activate them one at a time, starting with "
                "the one whose description best fits the task."
            ),
        }
    return dict(combo)


def dedupe_skills(names: Iterable[str]) -> list[str]:
    """Return *names* in order with duplicates removed (preserves first occurrence)."""
    seen: set[str] = set()
    result: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            result.append(name)
    return result
