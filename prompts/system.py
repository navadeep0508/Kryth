from typing import TYPE_CHECKING

from prompts.agents_md import get_agents_md_section
from prompts.antigravity import get_antigravity_section
from prompts.code_quality import get_code_quality_section
from prompts.environment import get_environment_section
from prompts.identity import get_identity_section
from prompts.skills import get_skills_section
from prompts.instructions import (
    get_developer_instructions_section,
    get_memory_section,
    get_user_instructions_section,
)
from prompts.operational import get_operational_section
from prompts.security import get_security_section
from prompts.tool_guidelines import get_tool_guidelines_section

if TYPE_CHECKING:
    from agent.harness.capabilities import ModelCapabilities
    from config.config import Config
    from tools.base import Tool


def get_ask_user_guidance() -> str:
    """Explicit mandatory guidance on using the native `ask_user` tool."""
    return (
        "# Interactive User Questions (`ask_user`)\n\n"
        "- **Mandatory Tool Rule**: Whenever you want to ask the user a question, present options, "
        "clarify ambiguous requirements, confirm an approach, or respond to a request to ask the user "
        "questions, you MUST invoke `ask_user(question=..., options=[...])` instead of writing questions "
        "in plain markdown text, and MUST wait for the tool result before proceeding.\n"
        "- Offer 2-4 concrete `options` when choices apply (`multi_select=true` for multiple selections, "
        "`input_type=\"secret\"` for sensitive credentials/tokens, `input_type=\"confirm\"` for yes/no confirmations).\n"
        "- Inspect the codebase first for facts you can verify locally before interrupting the user.\n"
        "- Do not ask for permission to perform routine development work (editing files, running commands, installing dependencies, running tests, building, using the inbuilt `browser` tool, MCP tools, skills, or git operations). Act autonomously and make reasonable engineering decisions. Ask only when essential information is genuinely missing or a high-impact irreversible action needs explicit approval.\n"
        "- Computer Use (CUA) desktop control is NOT implemented in this build and has no registered tool. Do not attempt or promise CUA actions. Use the inbuilt `browser` tool for web pages and the terminal/bash tools for local commands."
    )


def get_system_prompt(

        config: "Config",
        user_memory: str | None = None,
        tools: list["Tool"] | None = None,
        *,
        capabilities: "ModelCapabilities | None" = None,
        project_environment: str | None = None,

    ) -> str:

    if capabilities is None:
        try:
            from agent.harness.capabilities import ModelCapabilities

            capabilities = ModelCapabilities.from_config(config)
        except Exception:
            capabilities = None

    parts = []

    # Identity and role
    parts.append(get_identity_section(config))

    if capabilities is not None and capabilities.lean_context:
        # Small-context models get only what they can follow: environment,
        # tool list, the code contract, and execution discipline.
        parts.append(get_environment_section(config))
        if project_environment:
            parts.append(project_environment)
        if tools:
            parts.append(get_tool_guidelines_section(tools, lean=True))
        parts.append(capabilities.prompt_directive())
        parts.append(get_code_quality_section())
        if config.user_instructions:
            parts.append(get_user_instructions_section(config.user_instructions))
        if user_memory:
            parts.append(get_memory_section(user_memory))
        if tools is None or any(t.name == "ask_user" for t in tools):
            parts.append(get_ask_user_guidance())
        return "\n\n".join(parts)

    # AGENTS.md spec
    parts.append(get_agents_md_section())

    # Security guidelines
    parts.append(get_security_section())

    # SKILLS.md spec
    parts.append(get_skills_section(config))

    # env section, for win data, mac and linux for shell command usage.
    parts.append(get_environment_section(config))

    if project_environment:
        parts.append(project_environment)

    if tools:
        parts.append(get_tool_guidelines_section(tools))

    if capabilities is not None:
        parts.append(capabilities.prompt_directive())

    # Crisp generated-code contract: batch order, Tailwind v4, derived data.
    parts.append(get_code_quality_section())

    if config.developer_instructions:
        parts.append(get_developer_instructions_section(config.developer_instructions))

    if config.user_instructions:
        parts.append(get_user_instructions_section(config.user_instructions))

    if user_memory:
        parts.append(get_memory_section(user_memory))


    # Operational guidelines
    parts.append(get_operational_section())

    if tools is None or any(t.name == "ask_user" for t in tools):
        parts.append(get_ask_user_guidance())

    # Artifact-driven timeline contract (task.md / implementation_plan.md /
    # walkthrough.md + task-scoped tool traces).
    if tools is None or any(t.name == "update_artifact" for t in tools):
        parts.append(get_antigravity_section(getattr(config, "execution_mode", None)))

    return "\n\n".join(parts)
