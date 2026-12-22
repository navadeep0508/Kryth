"""Development skills: discovery, activation, conflicts, hub payload, browser guard."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import tools.skills.loader as loader_mod
from config.config import Config
from prompts.skills import get_skills_section
from tools.base import ToolInvocation
from tools.skills.activation import (
    TASK_PROFILES,
    WORKFLOW_PHASES,
    match_profiles,
    plan_skills,
    profile_table,
)
from tools.skills.loader import SkillLoader, get_builtin_skills_dir, parse_skill_frontmatter
from tools.skills.orchestration import skill_combination_for
from tools.skills.retrieval import rank_skills
from tools.skills.skill_tools import SkillPlanTool, SkillSearchTool

EXPECTED_DEVELOPMENT_SKILLS = {
    "architecture-planning",
    "repository-exploration",
    "clean-code-refactoring",
    "python-engineering",
    "rust-engineering",
    "react-typescript",
    "tauri2-desktop",
    "sqlite-data",
    "agent-mcp-development",
    "security-review",
    "code-review",
    "git-release-engineering",
    "performance-diagnosis",
    "browser-testing",
    "test-strategy",
    "api-development",
}

EXPECTED_VENDORED_SKILLS = {
    "brainstorming",
    "systematic-debugging",
    "test-driven-development",
    "verification-before-completion",
    "writing-plans",
    "requesting-code-review",
}


def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(loader_mod, "get_config_dir", lambda: tmp_path / "cfg")
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    return Config(cwd=workspace)


def _write_skill(root: Path, name: str, description: str, body: str = "BODY") -> None:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n"
        "metadata:\n  author: test\n  version: 9.9.9\n---\n\n" + body + "\n",
        encoding="utf-8",
    )


# ─── Discovery ──────────────────────────────────────────────────────────────


def test_development_and_vendored_skills_are_discovered(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    index = SkillLoader(config).discover(force=True)

    assert not (EXPECTED_DEVELOPMENT_SKILLS - set(index))
    assert not (EXPECTED_VENDORED_SKILLS - set(index))

    for name in EXPECTED_DEVELOPMENT_SKILLS:
        meta = index[name]
        assert meta.scope == "builtin"
        assert meta.description
        assert meta.metadata.get("author") == "KRYTH"
        assert meta.metadata.get("version")
        assert meta.license == "KRYTH-Proprietary"
        assert meta.metadata.get("activation-triggers")
        assert meta.to_dict()["version"] == meta.metadata["version"]
        assert meta.to_dict()["source"] is None


def test_every_builtin_skill_has_valid_frontmatter(tmp_path, monkeypatch):
    _isolated(tmp_path, monkeypatch)
    skill_files = sorted(get_builtin_skills_dir().rglob("SKILL.md"))
    assert skill_files

    names: list[str] = []
    for skill_md in skill_files:
        fields, body = parse_skill_frontmatter(skill_md.read_text(encoding="utf-8"))
        name = str(fields.get("name") or "")
        assert name, f"{skill_md} has no name"
        assert name.islower() and " " not in name, f"{skill_md} name is not kebab-case"
        assert fields.get("description"), f"{skill_md} has no description"
        assert body.strip(), f"{skill_md} has an empty body"
        names.append(name)

    assert len(names) == len(set(names)), "duplicate skill names inside builtin"


def test_vendored_superpowers_skills_keep_their_license(tmp_path, monkeypatch):
    _isolated(tmp_path, monkeypatch)
    vendor = get_builtin_skills_dir() / "vendor"
    license_text = (vendor / "superpowers" / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text and "Jesse Vincent" in license_text

    attribution = (vendor / "README.md").read_text(encoding="utf-8")
    assert "obra/superpowers" in attribution
    assert "CC-BY-SA" in attribution


# ─── Activation ─────────────────────────────────────────────────────────────


def test_activation_table_covers_the_required_task_shapes():
    for key in (
        "fix-python-bug", "build-feature", "rust-backend", "react-optimization",
        "security-audit", "release", "debug", "refactor", "review",
        "data-migration", "agent-tool", "browser-test", "explore-repo", "api-contract",
    ):
        assert key in TASK_PROFILES, f"missing task profile {key}"
        assert TASK_PROFILES[key].skills
        assert TASK_PROFILES[key].triggers

    installed = EXPECTED_DEVELOPMENT_SKILLS | EXPECTED_VENDORED_SKILLS
    unknown = {
        name
        for profile in TASK_PROFILES.values()
        for name in profile.skills
        if name not in installed
    }
    assert not unknown, f"profiles reference non-existent skills: {sorted(unknown)}"


@pytest.mark.parametrize(
    "task, expected_first, expected_member",
    [
        ("fix the failing pytest in safety/approval.py with a traceback", "systematic-debugging", "python-engineering"),
        ("build a new feature for the workspace switcher", "brainstorming", "test-driven-development"),
        ("add a tauri command in src-tauri and run clippy", "rust-engineering", "security-review"),
        ("the react component re-renders too much, optimize it", "react-typescript", "performance-diagnosis"),
        ("do a security audit of the approval bypass", "security-review", "code-review"),
        ("prepare a release and build the installer", "git-release-engineering", "verification-before-completion"),
        ("change the sqlite schema with a migration", "sqlite-data", "test-strategy"),
        ("add an mcp server and a tool schema", "agent-mcp-development", "security-review"),
    ],
)
def test_plan_skills_selects_installed_skills(tmp_path, monkeypatch, task, expected_first, expected_member):
    config = _isolated(tmp_path, monkeypatch)
    plan = plan_skills(SkillLoader(config), task)

    assert plan.skills, f"no skills selected for: {task}"
    assert plan.skills[0] == expected_first, f"{task} -> {plan.skills}"
    assert expected_member in plan.skills, f"{task} -> {plan.skills}"
    assert plan.missing == []


def test_plan_order_follows_the_development_workflow(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    plan = plan_skills(SkillLoader(config), "implement a new feature with tests")

    assert plan.skills[0] in {"brainstorming", "architecture-planning"}
    assert plan.skills[-1] == "verification-before-completion"
    assert WORKFLOW_PHASES[-1] == "verify"


def test_no_matching_text_falls_back_to_general_development():
    profiles = match_profiles("zzz qqq unrelated text")
    assert [profile.key for profile in profiles] == ["general-development"]


def test_disabled_skills_are_not_planned(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    config.skills.disabled = ["python-engineering"]
    plan = plan_skills(SkillLoader(config), "fix the failing pytest")

    assert "python-engineering" not in plan.skills
    assert "python-engineering" in plan.missing


def test_skill_plan_tool_reports_plan_and_forced_profile(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    tool = SkillPlanTool(config)

    async def scenario():
        result = await tool.execute(
            ToolInvocation(cwd=config.cwd, params={"task": "prepare a release build"})
        )
        assert result.success
        assert "git-release-engineering" in result.output
        assert result.metadata["skill_plan"]["skills"]

        forced = await tool.execute(
            ToolInvocation(cwd=config.cwd, params={"task": "anything", "profile": "security-audit"})
        )
        assert forced.success
        assert forced.metadata["skill_plan"]["profiles"][0]["key"] == "security-audit"

    asyncio.run(scenario())


def test_development_intents_share_the_orchestration_entry_point():
    combo = skill_combination_for("fix the failing pytest with a traceback")
    assert combo["skills"][0] == "systematic-debugging"
    assert combo["profiles"] == ["fix-python-bug"]

    design = skill_combination_for("redesign the application dashboard landing page")
    assert design["lead"] in {"frontend-design", "taste"}


# ─── Retrieval and prompt context ───────────────────────────────────────────


def test_natural_language_search_finds_stack_skills(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    loader = SkillLoader(config)

    ranked = rank_skills("rust borrow checker error in cargo build", loader, max_results=5)
    assert ranked and ranked[0].name == "rust-engineering"

    ranked_py = rank_skills("pytest asyncio event loop warning", loader, max_results=5)
    assert any(match.name == "python-engineering" for match in ranked_py)

    async def scenario():
        result = await SkillSearchTool(config).execute(
            ToolInvocation(cwd=config.cwd, params={"query": "sqlite migration transaction"})
        )
        assert result.success
        payload = json.loads(result.output)
        assert any(skill["name"] == "sqlite-data" for skill in payload["skills"])

    asyncio.run(scenario())


def test_prompt_carries_the_activation_table_but_no_bodies(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    section = get_skills_section(config)

    assert "Development Skills Activation (Built-in)" in section
    assert "skill_plan" in section
    assert "- Fix a Python bug:" in section
    assert "Circuit Breaker" not in section
    assert "No optimization without a measurement" not in section
    assert len(section) < 14000

    rows = profile_table(SkillLoader(config))
    assert rows and all(len(row) == 3 for row in rows)


# ─── Conflicts, scope and hub payload ───────────────────────────────────────


def test_workspace_skill_shadows_builtin_and_conflict_is_reported(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    _write_skill(Path(config.cwd) / ".agents" / "skills", "python-engineering", "Local", body="WORKSPACE BODY")

    loader = SkillLoader(config)
    index = loader.discover(force=True)

    assert index["python-engineering"].scope == "workspace"
    conflicts = {item["name"]: item for item in loader.conflicts()}
    assert conflicts["python-engineering"]["kept_scope"] == "workspace"
    assert conflicts["python-engineering"]["shadowed"][0]["scope"] == "builtin"
    assert "WORKSPACE BODY" in loader.load_skill("python-engineering").body


def test_hub_payload_carries_provenance_and_conflicts(tmp_path, monkeypatch):
    from kryth.bridge.service import KrythService

    config = _isolated(tmp_path, monkeypatch)
    _write_skill(Path(config.cwd) / ".agents" / "skills", "code-review", "Local", body="LOCAL")

    async def _noop(_event):
        return None

    payload = KrythService(config, emit=_noop)._collect_skills_payload(force=True)
    by_name = {item["name"]: item for item in payload["skills"]}

    entry = by_name["git-release-engineering"]
    assert entry["license"] == "KRYTH-Proprietary"
    assert entry["author"] == "KRYTH"
    assert entry["version"] == "1.0.0"
    assert entry["scope"] == "builtin"

    assert any(conflict["name"] == "code-review" for conflict in payload["conflicts"])
    assert payload["task_profiles"]
    assert any(row["label"] == "Prepare a release" for row in payload["activation"])


def test_browser_skill_preserves_kryth_browser_ownership(tmp_path, monkeypatch):
    config = _isolated(tmp_path, monkeypatch)
    loader = SkillLoader(config)
    index = loader.discover(force=True)

    forbidden = {"agent-browser", "vercel-agent-browser", "playwright-agent", "browser-agent"}
    assert not (forbidden & set(index))

    body = loader.load_skill("browser-testing").body
    assert "KRYTH Browser" in body
    assert "Playwright" in body
    assert "competing" in body
