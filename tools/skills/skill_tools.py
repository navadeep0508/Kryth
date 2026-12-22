"""Built-in lazy meta-tools for Open Agent Skills (`skill_search`, `skill_load`)."""

from __future__ import annotations

import json
from pydantic import BaseModel, Field

from config.config import Config
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from tools.skills.loader import SkillLoader
from tools.skills.retrieval import rank_skills, skill_retrieval


class SkillSearchParams(BaseModel):
    query: str = Field(
        default="",
        description="Optional keyword or natural-language filter to match installed skills "
        "by name, description, activation triggers, or design role.",
    )
    include_disabled: bool = Field(
        default=False,
        description="Whether to include disabled skills in the returned list.",
    )
    min_score: float = Field(
        default=0.0,
        description="Minimum relevance score (0-100+) a skill must reach to be returned.",
    )
    max_results: int | None = Field(
        default=None,
        description="Maximum number of skills to return (ranked by relevance).",
    )


class SkillPlanParams(BaseModel):
    task: str = Field(
        description="What the user is trying to accomplish, in their words (e.g. 'fix the failing pytest in safety/approval.py').",
    )
    profile: str | None = Field(
        default=None,
        description="Optional exact task profile key to force (e.g. 'security-audit', 'release').",
    )
    limit: int = Field(
        default=2,
        ge=1,
        le=4,
        description="How many matching task profiles to merge (default 2).",
    )


class SkillLoadParams(BaseModel):
    name: str = Field(
        description="Exact installed skill name to load lazily (from the skill index or `skill_search`).",
    )
    resource: str | None = Field(
        default=None,
        description="Optional relative path inside the skill folder (e.g. 'references/guide.md' or 'scripts/check.py').",
    )


class SkillSearchTool(Tool):
    """Search installed Open Agent Skills (`SKILL.md` index) without loading bodies."""

    name = "skill_search"
    description = (
        "List or search installed Open Agent Skills (`name`, `description`, `scope`) "
        "using lightweight frontmatter metadata without loading full skill bodies."
    )
    kind = ToolKind.READ
    schema = SkillSearchParams

    def __init__(self, config: Config, loader: SkillLoader | None = None) -> None:
        super().__init__(config)
        self._loader = loader or SkillLoader(config)

    def is_mutating(self, params: dict) -> bool:
        return False

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = SkillSearchParams(**invocation.params)
        matches = rank_skills(
            params.query,
            self._loader,
            min_score=params.min_score,
            max_results=params.max_results,
            include_disabled=params.include_disabled,
        )
        if not matches:
            msg = "No matching installed skills found." if params.query.strip() else "No skills are currently installed."
            return ToolResult.success_result(msg, metadata={"skills": []})
        skills = [m.to_dict(include_explanation=True) for m in matches]
        return ToolResult.success_result(
            json.dumps({"skills": skills}, indent=2, ensure_ascii=False),
            metadata={
                "skills": skills,
                "query": params.query,
                "count": len(skills),
                "ranked": True,
            },
        )


class SkillPlanTool(Tool):
    """Select the installed skills a task needs, in the order to load them."""

    name = "skill_plan"
    description = (
        "Given the current task, return the installed skills that apply, in the order they "
        "should be loaded with `skill_load`. Use it before planning or editing when unsure "
        "which skills apply (bug fixes, features, Rust/Tauri, React, security, release, "
        "SQLite, MCP/tool work, browser testing)."
    )
    kind = ToolKind.READ
    schema = SkillPlanParams

    def __init__(self, config: Config, loader: SkillLoader | None = None) -> None:
        super().__init__(config)
        self._loader = loader or SkillLoader(config)

    def is_mutating(self, params: dict) -> bool:
        return False

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        from tools.skills.activation import WORKFLOW_PHASES, plan_skills

        params = SkillPlanParams(**invocation.params)
        plan = plan_skills(
            self._loader,
            params.task,
            profile=params.profile,
            limit=params.limit,
        )
        lines = [f"# Skill plan: {plan.label}", ""]
        lines.append("Workflow: " + " → ".join(phase.capitalize() for phase in WORKFLOW_PHASES))
        if plan.skills:
            lines.append("")
            lines.append("Load in this order with `skill_load(name=...)` and only load what you use:")
            for index, name in enumerate(plan.skills, start=1):
                lines.append(f"{index}. `{name}`")
        else:
            lines.append("")
            lines.append("No matching installed skill; proceed with the repository conventions.")
        if plan.missing:
            lines.append("")
            lines.append("Not installed (skipped): " + ", ".join(f"`{name}`" for name in plan.missing))
        if plan.truncated:
            lines.append("")
            lines.append(
                "Also applicable, load only if the task needs it: "
                + ", ".join(f"`{name}`" for name in plan.truncated)
            )
        return ToolResult.success_result(
            "\n".join(lines),
            metadata={"skill_plan": plan.to_dict()},
        )


class SkillLoadTool(Tool):
    """Lazily load full `SKILL.md` instructions or bundled resource files on demand."""


    name = "skill_load"
    description = (
        "Lazily load a specific Open Agent Skill's `SKILL.md` instructions (or one of its "
        "bundled `references/`, `scripts/`, or `assets/` files) when needed for the current task."
    )
    kind = ToolKind.READ
    schema = SkillLoadParams

    def __init__(self, config: Config, loader: SkillLoader | None = None) -> None:
        super().__init__(config)
        self._loader = loader or SkillLoader(config)

    def is_mutating(self, params: dict) -> bool:
        return False

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = SkillLoadParams(**invocation.params)
        try:
            doc = self._loader.load_skill(params.name, resource=params.resource)
        except (KeyError, PermissionError, FileNotFoundError) as exc:
            return ToolResult.error_result(str(exc), metadata={"error_retryable": False})
        except OSError as exc:
            return ToolResult.error_result(f"Failed to read skill '{params.name}': {exc}")

        if params.resource:
            header = f"# Skill `{doc.meta.name}` — Resource `{doc.resource_path}`"
            return ToolResult.success_result(
                f"{header}\n\n{doc.resource_content or ''}",
                truncated=doc.truncated,
                metadata={
                    "skill_name": doc.meta.name,
                    "resource": doc.resource_path,
                    "allowed_tools": list(doc.meta.allowed_tools),
                },
            )

        lines = [
            f"# Skill: {doc.meta.name} ({doc.meta.scope})",
            f"Directory: {doc.meta.base_dir}",
        ]
        if doc.meta.allowed_tools:
            lines.append(f"Suggested/Allowed Tools: {', '.join(doc.meta.allowed_tools)}")
        if doc.resources:
            lines.append(f"Bundled Resources: {', '.join(doc.resources)}")
        lines.append("")
        lines.append(doc.body)
        return ToolResult.success_result(
            "\n".join(lines),
            truncated=doc.truncated,
            metadata={
                "skill_name": doc.meta.name,
                "base_dir": str(doc.meta.base_dir),
                "resources": list(doc.resources),
                "allowed_tools": list(doc.meta.allowed_tools),
            },
        )
