"""Task-based skill activation on top of the existing `SkillLoader`.

This module does not load or index skills itself. It maps a task description to
the *names* of installed skills that should be loaded for that task, in the order
they should be applied (process skills first, then domain skills, then the
verification gate). The agent then loads only those bodies with the existing
`skill_load` tool, which keeps the system prompt to metadata.

Design rules
------------
* No parallel registry: every name is resolved against `SkillLoader.discover()`.
* Deterministic: profile order is fixed, scoring is a pure function of the text.
* Declarative: profiles are data (`TASK_PROFILES`), so the prompt section and the
  `skill_plan` tool render the same table.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from tools.skills.loader import SkillLoader

# Canonical orchestration order for every development workflow.
WORKFLOW_PHASES: tuple[str, ...] = (
    "understand",
    "explore",
    "plan",
    "implement",
    "test",
    "review",
    "verify",
)


@dataclass(frozen=True)
class TaskProfile:
    """A task shape and the installed skills that serve it, in load order."""

    key: str
    label: str
    triggers: tuple[str, ...]
    skills: tuple[str, ...]
    summary: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "triggers": list(self.triggers),
            "skills": list(self.skills),
            "summary": self.summary,
        }


# Ordered so that an exact-profile request is reproducible. `skills` is the load
# order: process/method first, domain second, verification last.
TASK_PROFILES: dict[str, TaskProfile] = {
    "fix-python-bug": TaskProfile(
        key="fix-python-bug",
        label="Fix a Python bug",
        triggers=(
            "python bug", "pytest fail", "failing python test", "traceback",
            "pytest", "asyncio error", "import error", "python exception",
        ),
        skills=("systematic-debugging", "python-engineering", "test-strategy", "verification-before-completion"),
        summary="Reproduce, isolate the Python root cause, fix, prove with pytest.",
    ),
    "build-feature": TaskProfile(
        key="build-feature",
        label="Build a feature",
        triggers=(
            "build", "implement", "add feature", "new feature", "create",
            "add support", "scaffold",
        ),
        skills=("brainstorming", "architecture-planning", "test-driven-development", "code-review", "verification-before-completion"),
        summary="Brainstorm, plan, implement test-first, review, verify.",
    ),
    "rust-backend": TaskProfile(
        key="rust-backend",
        label="Change the Rust/Tauri backend",
        triggers=(
            "rust", "cargo", "tauri command", "src-tauri", "clippy", "borrow",
            "sidecar supervision",
        ),
        skills=("rust-engineering", "tauri2-desktop", "security-review", "test-strategy", "verification-before-completion"),
        summary="Ownership/error design, capability review, native tests.",
    ),
    "react-optimization": TaskProfile(
        key="react-optimization",
        label="Optimize or restructure the React UI",
        triggers=(
            "react", "typescript", "component", "re-render", "rerender", "frontend",
            "zustand", "vitest", "tsx",
        ),
        skills=("react-typescript", "performance-diagnosis", "code-review", "verification-before-completion"),
        summary="Measure render cost, restructure, review, type-check and test.",
    ),
    "security-audit": TaskProfile(
        key="security-audit",
        label="Security audit or hardening",
        triggers=(
            "security", "vulnerability", "audit", "exploit", "injection",
            "credential", "secret", "approval bypass", "cve", "threat model",
        ),
        skills=("security-review", "code-review", "test-strategy", "verification-before-completion"),
        summary="Threat model, review at trust boundaries, add regression tests.",
    ),
    "release": TaskProfile(
        key="release",
        label="Prepare a release",
        triggers=(
            "release", "package", "installer", "build the app", "ship",
            "version bump", "signing", "msi", "nsis",
        ),
        skills=("git-release-engineering", "tauri2-desktop", "test-strategy", "verification-before-completion"),
        summary="Version, regenerate, build, install-test, record evidence.",
    ),
    "debug": TaskProfile(
        key="debug",
        label="Diagnose a failure",
        triggers=(
            "debug", "why is", "root cause", "fails", "failure", "error",
            "flaky", "regression", "stack trace",
        ),
        skills=("systematic-debugging", "test-strategy", "verification-before-completion"),
        summary="Reproduce, isolate, hypothesize, fix, verify the reproduction.",
    ),
    "refactor": TaskProfile(
        key="refactor",
        label="Refactor existing code",
        triggers=("refactor", "clean up", "simplify", "split module", "technical debt", "duplication"),
        skills=("clean-code-refactoring", "test-strategy", "code-review"),
        summary="Characterize behavior, move in small steps, verify unchanged.",
    ),
    "review": TaskProfile(
        key="review",
        label="Review code or a diff",
        triggers=("review", "pull request", "pr review", "diff", "code quality"),
        skills=("code-review", "security-review"),
        summary="Correctness first, then regressions, security, clarity, tests.",
    ),
    "data-migration": TaskProfile(
        key="data-migration",
        label="Change the SQLite schema or data",
        triggers=("sqlite", "schema", "migration", "database", "index", "query plan", "transaction"),
        skills=("sqlite-data", "test-strategy", "verification-before-completion"),
        summary="Forward-only migration, transaction, plan check, upgrade test.",
    ),
    "agent-tool": TaskProfile(
        key="agent-tool",
        label="Add or change an agent tool, MCP server or skill",
        triggers=(
            "tool", "mcp", "skill", "approval", "agent loop", "prompt",
            "orchestration", "context window",
        ),
        skills=("agent-mcp-development", "security-review", "test-strategy"),
        summary="Schema, approval footprint, MCP lifecycle, context budget.",
    ),
    "browser-test": TaskProfile(
        key="browser-test",
        label="Test a web app in the browser",
        triggers=("browser", "web page", "screenshot", "e2e", "playwright", "ui test", "localhost page"),
        skills=("browser-testing", "test-strategy"),
        summary="Use KRYTH Browser only; observe, act, assert, clean up.",
    ),
    "explore-repo": TaskProfile(
        key="explore-repo",
        label="Understand an unfamiliar repository",
        triggers=("explore", "unfamiliar", "how does this work", "architecture", "map the repo", "dependencies"),
        skills=("repository-exploration", "architecture-planning"),
        summary="Entry points, module graph, contracts, tests, unknowns.",
    ),
    "api-contract": TaskProfile(
        key="api-contract",
        label="Change an API or bridge contract",
        triggers=(
            "api", "endpoint", "bridge command", "websocket", "protocol",
            "json contract", "request shape", "response shape",
        ),
        skills=("api-development", "test-strategy", "verification-before-completion"),
        summary="Contract first, additive compatibility, tested error shapes.",
    ),
    "general-development": TaskProfile(
        key="general-development",
        label="General development task",
        triggers=(),
        skills=("repository-exploration", "architecture-planning", "test-strategy", "verification-before-completion"),
        summary="Fallback: understand, plan, test, verify.",
    ),
}


@dataclass
class SkillPlan:
    """Resolution of a task description to installed skills."""

    task: str
    profiles: list[TaskProfile] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    # Not installed (or disabled): a real gap the caller should know about.
    missing: list[str] = field(default_factory=list)
    # Installed but beyond `max_skills` for this task — load only if needed.
    truncated: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return " + ".join(profile.label for profile in self.profiles) or "General development task"

    def to_dict(self) -> dict[str, object]:
        return {
            "task": self.task,
            "label": self.label,
            "profiles": [profile.to_dict() for profile in self.profiles],
            "skills": list(self.skills),
            "missing": list(self.missing),
            "truncated": list(self.truncated),
        }


def _score(profile: TaskProfile, text: str) -> int:
    return sum(1 for trigger in profile.triggers if trigger in text)


def match_profiles(task: str, *, limit: int = 2) -> list[TaskProfile]:
    """Return the best-matching profiles for *task*, most specific first."""

    text = " ".join((task or "").lower().split())
    scored = [
        (_score(profile, text), index, profile)
        for index, profile in enumerate(TASK_PROFILES.values())
    ]
    hits = sorted(
        ((score, index, profile) for score, index, profile in scored if score > 0),
        key=lambda item: (-item[0], item[1]),
    )
    if not hits:
        return [TASK_PROFILES["general-development"]]
    return [profile for _score_value, _index, profile in hits[: max(1, limit)]]


def plan_skills(
    loader: "SkillLoader",
    task: str,
    *,
    profile: str | None = None,
    limit: int = 2,
    max_skills: int = 6,
) -> SkillPlan:
    """Resolve *task* to installed, enabled skills in application order.

    A skill named by the matched profile but not installed is reported in
    ``missing`` instead of silently dropped, so a missing skill is visible in the
    trace rather than masquerading as "no relevant skill".
    """

    if profile:
        key = profile.strip().lower()
        chosen = [TASK_PROFILES[key]] if key in TASK_PROFILES else match_profiles(task, limit=limit)
    else:
        chosen = match_profiles(task, limit=limit)

    installed = {meta.name: meta for meta in loader.list_skills(include_disabled=False)}

    plan = SkillPlan(task=task, profiles=list(chosen))
    seen: set[str] = set()
    for active in chosen:
        for name in active.skills:
            if name in seen:
                continue
            seen.add(name)
            meta = installed.get(name)
            if meta is None or meta.disable_model_invocation:
                plan.missing.append(name)
                continue
            if len(plan.skills) >= max_skills:
                plan.truncated.append(name)
                continue
            plan.skills.append(name)
    return plan


def available_skills(loader: "SkillLoader") -> list[str]:
    """Installed, model-invocable skill names."""

    return [
        meta.name
        for meta in loader.list_skills(include_disabled=False)
        if not meta.disable_model_invocation
    ]


def profile_table(loader: "SkillLoader") -> list[tuple[str, str, str]]:
    """(label, when to use, installed skills) rows for prompt rendering."""

    installed = set(available_skills(loader))
    rows: list[tuple[str, str, str]] = []
    for profile in TASK_PROFILES.values():
        if profile.key == "general-development":
            continue
        skills = [name for name in profile.skills if name in installed]
        if not skills:
            continue
        rows.append((profile.label, ", ".join(profile.triggers[:4]), ", ".join(skills)))
    return rows


__all__ = [
    "WORKFLOW_PHASES",
    "TaskProfile",
    "SkillPlan",
    "TASK_PROFILES",
    "match_profiles",
    "plan_skills",
    "available_skills",
    "profile_table",
]
