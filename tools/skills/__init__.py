"""Open Agent Skills (`SKILL.md`) discovery, lazy loading, and Vercel CLI installer."""

from tools.skills.installer import (
    InspectedSkillCandidate,
    ParsedSkillSource,
    SkillInspectResult,
    SkillInstallError,
    SkillInstallResult,
    SkillSearchHit,
    find_skills,
    inspect_skill_source,
    install_skill,
    install_skills,
    parse_skill_source,
    remove_skill,
)
from tools.skills.loader import (
    SkillDocument,
    SkillLoader,
    SkillMetadata,
    get_builtin_skills_dir,
    parse_skill_frontmatter,
)
from tools.skills.activation import TASK_PROFILES, SkillPlan, plan_skills
from tools.skills.orchestration import ORCHESTRATIONS, orchestrate, skill_combination_for
from tools.skills.retrieval import SkillMatch, rank_skills, skill_retrieval
from tools.skills.skill_tools import SkillLoadTool, SkillPlanTool, SkillSearchTool

__all__ = [
    "InspectedSkillCandidate",
    "ParsedSkillSource",
    "SkillDocument",
    "SkillInspectResult",
    "SkillInstallError",
    "SkillInstallResult",
    "SkillLoader",
    "SkillLoadTool",
    "SkillMetadata",
    "SkillPlan",
    "SkillPlanTool",
    "TASK_PROFILES",
    "plan_skills",
    "SkillSearchHit",
    "SkillSearchTool",
    "find_skills",
    "get_builtin_skills_dir",
    "inspect_skill_source",
    "install_skill",
    "install_skills",
    "parse_skill_source",
    "parse_skill_frontmatter",
    "remove_skill",
]
