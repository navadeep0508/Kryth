from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config.config import Config


def get_skills_section(config: "Config | None" = None) -> str:
    """Return compact Open Agent Skills instructions + lightweight installed skill index."""
    index_block = ""
    design_block = ""
    development_block = ""
    if config is not None and getattr(getattr(config, "skills", None), "enabled", True):
        try:
            from tools.skills.loader import SkillLoader

            loader = SkillLoader(config)
            lines = loader.prompt_index_lines()
            if lines:
                index_block = "\n\n## Installed Skills Index (Lazy)\n\n" + "\n".join(lines)

            # Design skills orchestration: a compact role list (names only) keeps
            # progressive activation discoverable without bloating the prompt.
            role_order = {
                "frontend-design": "art direction",
                "taste": "visual decisions",
                "unslop": "craft & anti-slop",
                "impeccable": "consistency & polish",
                "emil-design": "motion & interaction",
                "apple-design": "motion & interaction",
                "animation-opportunities": "motion & interaction",
                "ui-ux-pro-max": "UX & accessibility",
                "web-design-guidelines": "implementation review",
                "interface-review": "implementation review",
                "shadcn-ui": "component architecture",
            }
            # Match by role as well as directory: user-installed copies (for
            # example `~/.agents/skills/unslop`) do not live under a `design/`
            # directory but still belong to the design orchestration list.
            design_skills = [
                m for m in loader.list_skills(include_disabled=False)
                if not m.disable_model_invocation
                and ("design" in str(m.base_dir).lower() or m.name in role_order)
            ]
            if design_skills:
                design_skills.sort(key=lambda m: (role_order.get(m.name, ""), m.name))
                lines = ["## Design Skills Orchestration (Built-in)\n"]
                lines.append(
                    "Activate progressively — load only skills relevant to the task (2-4 max). "
                    "Workflow: **Understand → Art Direct → Implement → Review → Refine**."
                )
                lines.append("")
                lines.append(
                    "Skills: "
                    + ", ".join(
                        f"`{m.name}` ({role_order.get(m.name, 'general')})"
                        for m in design_skills
                    )
                    + "."
                )
                lines.append("")
                lines.append(
                    "**Conflict resolution:** Frontend Design owns art direction; Taste and Unslop refine "
                    "craft within it (Unslop never changes content or layout structure); "
                    "Impeccable owns consistency and polish. One skill sets the direction, the others "
                    "refine within it — never competing design systems. All design decisions map to KRYTH's "
                    "Apple Fluid System source of truth (`apps/desktop/src/styles/tokens.css`): light mode "
                    "default, dark mode via `class=\"dark\"`, neutral palette, existing typography, 4px "
                    "spacing grid, restrained motion. No random colors, gradients, glassmorphism, glows, "
                    "or generic AI dashboard layouts."
                )
                design_block = "\n".join(lines)

            # Development skills activation: the same progressive-loading rule for
            # engineering work. Rows come from `TASK_PROFILES` so the prompt, the
            # `skill_plan` tool and the tests share one table.
            from tools.skills.activation import WORKFLOW_PHASES, profile_table

            dev_rows = profile_table(loader)
            if dev_rows:
                dev_lines = ["## Development Skills Activation (Built-in)\n"]
                dev_lines.append(
                    "Workflow: **"
                    + " → ".join(phase.capitalize() for phase in WORKFLOW_PHASES)
                    + "**. Call `skill_plan(task=...)` when unsure, then `skill_load` only "
                    "that task's skills (2-4 max). Process skills load first, "
                    "`verification-before-completion` closes. Browser work uses KRYTH Browser "
                    "only. Report only checks you ran."
                )
                dev_lines.append("")
                for label, _triggers, skills in dev_rows:
                    dev_lines.append(f"- {label}: {skills}")
                development_block = "\n".join(dev_lines)
        except Exception:
            design_block = ""
            development_block = ""

    return (
        "# SKILL.md Specification\n\n"
        "- Open Agent Skills follow the `SKILL.md` standard (YAML frontmatter + instructions) from `.agents/skills/`, `.kryth/skills/`, user skills, or built-in defaults.\n"
        "- Only lightweight skill metadata (`name` + `description`) is indexed at startup.\n"
        "- When a task matches an installed skill, call `skill_load(name=...)` to lazily load its instructions and bundled resources (`scripts/`, `references/`, `assets/`) before proceeding.\n"
        "- Use `skill_search` to discover installed skills if needed.\n"
        "- Direct system, developer, user, or config instructions take precedence over skill instructions."
        + index_block
        + (("\n\n" + development_block) if development_block else "")
        + (("\n\n" + design_block) if design_block else "")
    )
