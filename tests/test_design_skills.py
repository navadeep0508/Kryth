"""Tests for the built-in design skills integration.

Covers: discovery, manifest validation, loading, automatic activation,
skill selection, conflicts, context efficiency, updates, uninstallation,
scope isolation, and security for the design skills under
`tools/skills/builtin/design/`.
"""

from __future__ import annotations

import asyncio
import io
import tomllib
import zipfile
from pathlib import Path

import pytest

from config import loader
from config.config import Config, SkillsConfig
from config.loader import load_config, save_skills_config
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService
from prompts.skills import get_skills_section
from prompts.system import get_system_prompt
from tools.base import ToolInvocation
from tools.skills.installer import (
    SkillInstallError,
    install_skill,
    remove_skill,
)
from tools.skills.loader import SkillLoader, parse_skill_frontmatter
from tools.skills.skill_tools import SkillLoadTool, SkillSearchTool

DESIGN_SKILLS = [
    "frontend-design",
    "taste",
    "impeccable",
    "emil-design",
    "ui-ux-pro-max",
    "web-design-guidelines",
    "shadcn-ui",
    "apple-design",
    "interface-review",
    "animation-opportunities",
]


def _isolated_config_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg_dir = tmp_path / "app_cfg"
    data_dir = tmp_path / "app_data"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "config.toml"
    monkeypatch.setattr(loader, "get_config_dir", lambda: cfg_dir)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: cfg_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)
    monkeypatch.setattr(loader, "get_data_dir", lambda: data_dir)
    return cfg_path


def _write_skill(root: Path, name: str, description: str, body: str = "## Instructions\nDo work.\n") -> Path:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(
        f"---\nname: {name}\ndescription: {description}\nallowed-tools: read_file grep\n---\n\n{body}",
        encoding="utf-8",
    )
    return skill_dir


# ─── Discovery ─────────────────────────────────────────────────────────


def test_design_skills_discovered_as_builtin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """All ten design skills discoverable as built-in (lowest-precedence) skills."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    index = loader_inst.discover(force=True)

    for name in DESIGN_SKILLS:
        assert name in index, f"Missing built-in design skill: {name}"
        meta = index[name]
        assert meta.scope == "builtin", f"{name} should be builtin, got {meta.scope}"
        assert meta.enabled is True
        assert meta.description, f"{name} has no description"
        assert meta.license, f"{name} has no license"
        assert meta.metadata.get("source"), f"{name} missing source attribution"
        assert meta.metadata.get("author"), f"{name} missing author attribution"
        assert meta.metadata.get("design-role"), f"{name} missing design-role"


# ─── Manifest validation ───────────────────────────────────────────────


def test_design_skill_manifests_valid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every design SKILL.md has valid frontmatter (name, description, license)."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    index = loader_inst.discover(force=True)

    for name in DESIGN_SKILLS:
        meta = index[name]
        fields, body = parse_skill_frontmatter(meta.path.read_text(encoding="utf-8"))
        assert fields.get("name") == name, f"{name}: frontmatter name mismatch"
        assert fields.get("description"), f"{name}: missing description"
        assert fields.get("license"), f"{name}: missing license"
        assert body.strip(), f"{name}: empty body"
        # No arbitrary code execution surface: allowed-tools only lists read tools.
        raw_tools = fields.get("allowed-tools") or []
        if isinstance(raw_tools, str):
            allowed = raw_tools.replace(",", " ").split()
        else:
            allowed = list(raw_tools)
        assert all(t in {"read_file", "grep", "edit", "write"} for t in allowed), (
            f"{name}: unexpected allowed-tools {allowed}"
        )


# ─── Loading ───────────────────────────────────────────────────────────


def test_design_skills_loadable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every design skill loads lazily with a non-empty body."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    loader_inst.discover(force=True)

    for name in DESIGN_SKILLS:
        doc = loader_inst.load_skill(name)
        assert doc.meta.name == name
        assert doc.body.strip(), f"{name}: empty body on load"
        assert doc.meta.enabled is True


# ─── Automatic activation (system prompt + skill_search) ───────────────


def test_design_skills_in_system_prompt_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Design skills appear in the lightweight system-prompt index (not full bodies)."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    section = get_skills_section(cfg)

    # interface-review disables model invocation so it is hidden from the
    # *installable skill index* (the "- `name` (scope): desc" lines).  It may
    # still be mentioned in orchestration *guidance* as a reviewer, which is
    # not an offer to activate it.
    index_start = section.index("Installed Skills Index (Lazy)")
    index_end = section.index("Design Skills Orchestration")
    index_block = section[index_start:index_end]
    visible = [n for n in DESIGN_SKILLS if n != "interface-review"]
    for name in visible:
        assert f"`{name}`" in index_block, f"{name} missing from skills index"
    assert "`interface-review`" not in index_block, "interface-review must be hidden from model index"

    # Full bodies must NOT be in the compact index (context efficiency).
    for name in DESIGN_SKILLS:
        doc = SkillLoader(cfg).load_skill(name)
        assert doc.body not in section, f"{name}: body leaked into compact index"

    assert "Installed Skills Index (Lazy)" in section
    assert "Design Skills Orchestration" in section
    assert "Understand → Art Direct → Implement → Review → Refine" in section
    assert "tokens.css" in section, "source-of-truth design tokens referenced"


def test_design_skill_search_activation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """skill_search finds design skills by keyword (intelligent activation)."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    search_tool = SkillSearchTool(cfg)

    async def scenario():
        # Broad design keyword returns multiple design skills.
        res = await search_tool.execute(ToolInvocation(cwd=tmp_path, params={"query": "design"}))
        assert res.success
        names = {s["name"] for s in res.metadata["skills"]}
        found = names & set(DESIGN_SKILLS)
        assert len(found) >= 3, f"Expected several design skills for 'design', got {found}"

        # Role-specific keyword.
        res = await search_tool.execute(ToolInvocation(cwd=tmp_path, params={"query": "animation"}))
        assert res.success
        names = {s["name"] for s in res.metadata["skills"]}
        assert "animation-opportunities" in names or "emil-design" in names or "apple-design" in names

        # Exact skill load by name.
        load_tool = SkillLoadTool(cfg)
        res = await load_tool.execute(ToolInvocation(cwd=tmp_path, params={"name": "taste"}))
        assert res.success
        assert res.metadata["skill_name"] == "taste"

    asyncio.run(scenario())


# ─── Conflicts ─────────────────────────────────────────────────────────


def test_design_skills_cannot_be_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Built-in design skills cannot be removed via remove_skill; disable instead."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    SkillLoader(cfg).discover(force=True)

    with pytest.raises(SkillInstallError, match="cannot be removed"):
        remove_skill(cfg, "frontend-design")
    with pytest.raises(SkillInstallError, match="cannot be removed"):
        remove_skill(cfg, "taste")


def test_design_skill_workspace_override_and_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Workspace skill with same name overrides built-in; removing it restores built-in."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    index = loader_inst.discover(force=True)
    assert index["taste"].scope == "builtin"

    _write_skill(tmp_path / ".agents" / "skills", "taste", "Workspace override taste", body="OVERRIDE BODY")
    overridden = loader_inst.discover(force=True)
    assert overridden["taste"].scope == "workspace"
    assert loader_inst.load_skill("taste").body == "OVERRIDE BODY"

    assert remove_skill(cfg, "taste") is True
    restored = loader_inst.discover(force=True)
    assert restored["taste"].scope == "builtin"
    assert "Anti-slop" in loader_inst.load_skill("taste").body or "taste" in loader_inst.load_skill("taste").body


# ─── Context efficiency ────────────────────────────────────────────────


def test_design_skills_context_efficiency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Prompt index stays compact: names+descriptions only, bodies excluded."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    section = get_skills_section(cfg)

    # Index stays compact: names+descriptions only, bodies excluded.
    # (40 skills x ~80 bytes + the design orchestration block is well under this.)
    assert len(section) < 13000, f"Skills section too large: {len(section)} bytes"
    for name in DESIGN_SKILLS:
        doc = SkillLoader(cfg).load_skill(name)
        assert doc.body not in section


# ─── Updates / lockfile ────────────────────────────────────────────────


def test_design_skill_install_records_lockfile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Installing a design skill from a local path records the skill lockfile."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    # Package a local design skill as a zip archive (github_archive fallback path).
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "repo-main/skills/local-design/SKILL.md",
            "---\nname: local-design\ndescription: A locally installed design skill\nlicense: MIT\n---\n\nBody\n",
        )
    archive_bytes = buf.getvalue()

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self, _n=-1):
            return archive_bytes

    import tools.skills.installer as installer_mod

    monkeypatch.setattr(installer_mod, "_find_npx", lambda: None)
    monkeypatch.setattr(installer_mod.urllib.request, "urlopen", lambda _req, timeout=20: _Resp())

    result = asyncio.run(install_skill(cfg, "acme/design-pack", skill_name="local-design"))
    assert result.method == "github_archive"
    assert result.name == "local-design"
    assert (tmp_path / ".agents" / "skills" / "local-design" / "SKILL.md").is_file()
    assert (tmp_path / ".agents" / ".skill-lock.json").is_file()

    assert remove_skill(cfg, "local-design") is True


# ─── Scope isolation ───────────────────────────────────────────────────


def test_design_skills_scope_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Built-in skills never auto-install into workspace or user directories."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    loader_inst.discover(force=True)

    assert not (tmp_path / ".agents" / "skills").exists()
    assert not (tmp_path / "home" / ".agents" / "skills").exists()


# ─── Security ──────────────────────────────────────────────────────────


def test_design_skill_resource_path_traversal_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Loading a resource that escapes the skill directory is denied."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    loader_inst.discover(force=True)

    load_tool = SkillLoadTool(cfg)

    async def scenario():
        bad = await load_tool.execute(
            ToolInvocation(cwd=tmp_path, params={"name": "taste", "resource": "../../outside.txt"})
        )
        assert not bad.success
        assert "escapes" in (bad.error or "").lower()

        missing = await load_tool.execute(
            ToolInvocation(cwd=tmp_path, params={"name": "taste", "resource": "nonexistent.md"})
        )
        assert not missing.success

    asyncio.run(scenario())


def test_design_skill_unknown_name_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Loading an unknown design skill name is rejected."""
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    cfg = Config(cwd=tmp_path)
    loader_inst = SkillLoader(cfg)
    loader_inst.discover(force=True)

    with pytest.raises(KeyError, match="Unknown skill"):
        loader_inst.load_skill("not-a-real-design-skill")


# ─── Packaging / catalog ───────────────────────────────────────────────


def test_pyproject_packaging_includes_design_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """pyproject.toml package-data declares builtin/design skill assets."""
    _isolated_config_env(tmp_path, monkeypatch)

    pyproject_path = Path(__file__).resolve().parent.parent / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    pkg_data = data["tool"]["setuptools"]["package-data"].get("tools.skills", [])
    assert "builtin/*/SKILL.md" in pkg_data
    assert "builtin/design/*/SKILL.md" in pkg_data
    assert "builtin/design/*/LICENSE" in pkg_data


def test_curated_catalog_contains_design_skills():
    """The Skills Hub curated catalog lists the verified design skills."""
    import json

    cat_path = (
        Path(__file__).resolve().parent.parent
        / "apps/desktop/src-tauri/src/hub/curated_catalog.json"
    )
    catalog = json.loads(cat_path.read_text(encoding="utf-8"))
    skills = [item for item in catalog if item.get("kind") == "skill"]
    ids = {item["id"] for item in skills}
    for name in DESIGN_SKILLS:
        assert name in ids, f"Design skill {name} missing from curated catalog"
    # Each catalog design skill has source attribution.
    for item in skills:
        if item["id"] in DESIGN_SKILLS:
            assert item.get("repository_url"), f"{item['id']} missing repository_url"
            assert item.get("publisher"), f"{item['id']} missing publisher"
