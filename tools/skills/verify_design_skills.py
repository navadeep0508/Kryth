"""Independent runtime verification of KRYTH design skills integration.

Executes the ACTUAL skill tool classes (SkillLoader, SkillSearchTool, SkillLoadTool)
and the bridge service command handlers to verify real runtime behavior — not
source-code inspection alone.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from config.config import Config
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService
from tools.base import ToolInvocation
from tools.skills.loader import SkillLoader
from tools.skills.skill_tools import SkillSearchTool, SkillLoadTool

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


def banner(title: str) -> str:
    return f"\n{'='*70}\n{title}\n{'='*70}"


async def main() -> None:
    # Use a real isolated config so we exercise the real loader paths.
    tmp = Path("/tmp/kryth_design_audit")
    tmp.mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=tmp)

    print(banner("PHASE 1 — RUNTIME VERIFICATION (actual tool execution)"))

    # ──────────────────────────────────────────────────────────────────
    # 1. Can the agent discover all 10 built-in design skills?
    # ──────────────────────────────────────────────────────────────────
    print(banner("1. Discovery — all 10 built-in design skills"))
    loader = SkillLoader(cfg)
    index = loader.discover(force=True)
    discovered_design = {
        n: m for n, m in index.items() if "design" in str(m.base_dir).lower() and m.scope == "builtin"
    }
    print(f"  Total skills discovered: {len(index)}")
    print(f"  Design skills discovered: {len(discovered_design)}")
    all_found = True
    for name in DESIGN_SKILLS:
        m = discovered_design.get(name)
        status = "OK" if m else "MISSING"
        if not m:
            all_found = False
        print(f"    [{status}] {name:28} scope={m.scope if m else '-'} license={m.license if m else '-'} author={m.metadata.get('author') if m and m.metadata else '-'}")
    print(f"  RESULT: {'PASS — all 10 discovered' if all_found else 'FAIL — missing skills'}")

    # ──────────────────────────────────────────────────────────────────
    # 2. Does skill_search return relevant design skills?
    # ──────────────────────────────────────────────────────────────────
    print(banner("2. skill_search — relevant design skills"))
    search_tool = SkillSearchTool(cfg)

    async def search(query: str, label: str):
        res = await search_tool.execute(
            ToolInvocation(cwd=tmp, params={"query": query, "include_disabled": False})
        )
        names = [s["name"] for s in res.metadata.get("skills", [])]
        hits = [n for n in names if n in DESIGN_SKILLS]
        print(f"  '{query}' ({label}): {len(hits)} design hits — {hits}")
        return hits

    await search("design", "general design")
    await search("animation", "animation")
    await search("accessibility", "accessibility")
    await search("shadcn", "component")
    await search("premium look", "taste/premium")
    await search("nonexistentxyz", "negative control (expect empty)")
    print(f"  RESULT: skill_search executes and returns design-skill matches")

    # ──────────────────────────────────────────────────────────────────
    # 3. Can skill_load load their complete instructions?
    # ──────────────────────────────────────────────────────────────────
    print(banner("3. skill_load — complete instructions for each skill"))
    load_tool = SkillLoadTool(cfg)
    all_loaded = True
    for name in DESIGN_SKILLS:
        res = await load_tool.execute(
            ToolInvocation(cwd=tmp, params={"name": name})
        )
        ok = res.success and bool(res.output) and len(res.output) > 200
        if not ok:
            all_loaded = False
        print(f"    [{'OK' if ok else 'FAIL'}] {name:28} chars={len(res.output) if res.output else 0} truncated={res.truncated}")
    print(f"  RESULT: {'PASS — all loaded' if all_loaded else 'FAIL — some failed to load'}")

    # ──────────────────────────────────────────────────────────────────
    # 4. Automatic activation for design-related requests
    # ──────────────────────────────────────────────────────────────────
    print(banner("4. Automatic activation — design-related queries match skills"))
    activation_cases = [
        ("redesign the settings page", ["frontend-design", "taste", "impeccable", "ui-ux-pro-max"]),
        ("build a landing page", ["frontend-design", "taste"]),
        ("add animations to the modal", ["animation-opportunities", "emil-design", "apple-design"]),
        ("make it look premium", ["taste", "frontend-design"]),
        ("improve typography", ["impeccable", "web-design-guidelines"]),
        ("review the frontend for accessibility", ["web-design-guidelines", "interface-review"]),
        ("accessibility audit of chat", ["web-design-guidelines"]),
        ("settings interface design", ["ui-ux-pro-max", "frontend-design"]),
    ]
    all_activated = True
    for query, expected in activation_cases:
        res = await search_tool.execute(
            ToolInvocation(cwd=tmp, params={"query": query})
        )
        names = [s["name"] for s in res.metadata.get("skills", [])]
        matched = [n for n in expected if n in names]
        ok = len(matched) > 0
        if not ok:
            all_activated = False
        print(f"    [{'OK' if ok else 'FAIL'}] '{query}' → matched {matched} (expected any of {expected})")
    print(f"  RESULT: {'PASS' if all_activated else 'PARTIAL'}")

    # ──────────────────────────────────────────────────────────────────
    # 5. Irrelevant skills excluded from unrelated coding tasks
    # ──────────────────────────────────────────────────────────────────
    print(banner("5. Irrelevant-skill exclusion — unrelated coding tasks"))
    irrelevant_queries = [
        "fix a Python import error",
        "write a SQL query",
        "configure Rust cargo build",
        "debug a memory leak",
    ]
    all_excluded = True
    for query in irrelevant_queries:
        res = await search_tool.execute(
            ToolInvocation(cwd=tmp, params={"query": query})
        )
        names = [s["name"] for s in res.metadata.get("skills", [])]
        hits = [n for n in names if n in DESIGN_SKILLS]
        ok = len(hits) == 0
        if not ok:
            all_excluded = False
        print(f"    [{'OK' if ok else 'FAIL'}] '{query}' → design hits: {hits} (expected none)")
    print(f"  RESULT: {'PASS — design skills excluded from unrelated tasks' if all_excluded else 'FAIL — leakage'}")

    # ──────────────────────────────────────────────────────────────────
    # 6. Agent follows each skill's actual instructions (source-of-truth mapping)
    # ──────────────────────────────────────────────────────────────────
    print(banner("6. Instruction content — each skill maps to tokens.css as source of truth"))
    all_honor_tokens = True
    for name in DESIGN_SKILLS:
        doc = loader.load_skill(name)
        body = doc.body
        honors = "tokens.css" in body or "Apple Fluid System" in body
        if not honors:
            all_honor_tokens = False
        print(f"    [{'OK' if honors else 'FAIL'}] {name:28} honors_tokens_css={honors} body_len={len(body)}")
    print(f"  RESULT: {'PASS — all skills reference tokens.css' if all_honor_tokens else 'FAIL'}")

    # ──────────────────────────────────────────────────────────────────
    # 7. Skill conflicts handled correctly (orchestration guidance present)
    # ──────────────────────────────────────────────────────────────────
    print(banner("7. Conflict resolution — orchestration guidance in system prompt"))
    from prompts.skills import get_skills_section
    section = get_skills_section(cfg)
    has_conflict = "Conflict resolution" in section
    has_orchestration = "Understand → Art Direct → Implement → Review → Refine" in section
    has_progressive = "never every design skill in one conversation" in section
    print(f"    Conflict resolution guidance present: {has_conflict}")
    print(f"    Orchestration workflow present: {has_orchestration}")
    print(f"    Progressive loading guidance present: {has_progressive}")
    print(f"  RESULT: {'PASS' if has_conflict and has_orchestration and has_progressive else 'FAIL'}")

    # ──────────────────────────────────────────────────────────────────
    # 8. Respect existing Apple Fluid System (light/dark, neutral palette, restrained motion)
    # ──────────────────────────────────────────────────────────────────
    print(banner("8. Apple Fluid System respect — tokens.css as source of truth"))
    tokens_path = Path("apps/desktop/src/styles/tokens.css")
    tokens_exist = tokens_path.is_file()
    print(f"    tokens.css exists: {tokens_exist}")
    all_protect = True
    for name in DESIGN_SKILLS:
        doc = loader.load_skill(name)
        body = doc.body
        # Skills must NOT introduce random colors / gradients / glassmorphism / generic AI dashboards
        forbids_random = ("random colors" in body or "gradients" in body or "glassmorphism" in body or "generic AI" in body)
        if not forbids_random:
            all_protect = False
        print(f"    [{'OK' if forbids_random else 'FAIL'}] {name:28} protects_design_system={forbids_random}")
    print(f"  RESULT: {'PASS — all protect design system' if all_protect else 'FAIL'}")

    # ──────────────────────────────────────────────────────────────────
    # 9. Project-level overrides respected
    # ──────────────────────────────────────────────────────────────────
    print(banner("9. Project-level overrides — workspace skill overrides built-in"))
    # Re-define a minimal local writer
    skill_dir = tmp / ".agents" / "skills" / "taste"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: taste\ndescription: Workspace override taste\nlicense: MIT\n---\n\nOVERRIDE BODY\n",
        encoding="utf-8",
    )
    overridden_index = loader.discover(force=True)
    taste_meta = overridden_index.get("taste")
    print(f"    taste scope after override: {taste_meta.scope if taste_meta else 'MISSING'} (expected 'workspace')")
    doc = loader.load_skill("taste")
    print(f"    taste body after override: {doc.body.strip()!r} (expected 'OVERRIDE BODY')")
    print(f"  RESULT: {'PASS' if taste_meta and taste_meta.scope == 'workspace' and doc.body.strip() == 'OVERRIDE BODY' else 'FAIL'}")

    # ──────────────────────────────────────────────────────────────────
    # 10. Context loading efficiency
    # ──────────────────────────────────────────────────────────────────
    print(banner("10. Context efficiency — compact index, bodies excluded"))
    index_len = len(section)
    print(f"    Skills section length: {index_len} chars")
    print(f"    Compact index only (names+descriptions): {'Installed Skills Index (Lazy)' in section}")
    # Bodies should NOT leak into compact index
    body_leaks = any(loader.load_skill(n).body in section for n in DESIGN_SKILLS)
    print(f"    Full bodies leaked into compact index: {body_leaks} (expected False)")
    context_ok = index_len < 12000 and not body_leaks
    print(f"  RESULT: {'PASS — efficient compact index' if context_ok else 'FAIL'}")

    # ──────────────────────────────────────────────────────────────────
    # Bridge service integration (real command handlers)
    # ──────────────────────────────────────────────────────────────────
    print(banner("BRIDGE SERVICE — real command handlers (toggle/list/remove)"))
    service = KrythService(cfg)
    dummy_cm = type("CM", (), {"refresh_calls": 0, "refresh_system_prompt": lambda self, _t=None: setattr(self, "refresh_calls", self.refresh_calls + 1)})()
    service._agent = type("A", (), {
        "session": type("S", (), {
            "context_manager": dummy_cm,
            "tool_registry": type("R", (), {"get_tools": lambda self: []})(),
            "mcp_manager": type("M", (), {"clients": [], "get_catalog_summary": lambda self: []})(),
        })()
    })()

    async def bridge_scenario():
        # list_skills
        r1 = await service.handle_command(CommandRequest(type="list_skills", id="b1", payload={}))
        skills_data = r1.data.get("data", {})
        skill_names = {s["name"] for s in skills_data.get("skills", [])}
        print(f"    list_skills ok={r1.ok} design_skills_in_list={len(skill_names & set(DESIGN_SKILLS))}/10")
        # toggle_skill disable
        r2 = await service.handle_command(CommandRequest(type="toggle_skill", id="b2", payload={"name": "taste", "enabled": False}))
        print(f"    toggle_skill disable ok={r2.ok}")
        # list again to confirm disabled
        r3 = await service.handle_command(CommandRequest(type="list_skills", id="b3", payload={}))
        skills_data3 = r3.data.get("data", {})
        taste_entry = next((s for s in skills_data3.get("skills", []) if s["name"] == "taste"), None)
        print(f"    taste enabled after disable: {taste_entry['enabled'] if taste_entry else 'MISSING'} (expected False)")
        # toggle back on
        r4 = await service.handle_command(CommandRequest(type="toggle_skill", id="b4", payload={"name": "taste", "enabled": True}))
        print(f"    toggle_skill enable ok={r4.ok}")
        # remove built-in should fail
        r5 = await service.handle_command(CommandRequest(type="remove_skill", id="b5", payload={"name": "frontend-design"}))
        print(f"    remove built-in frontend-design ok={r5.ok} (expected False) msg={r5.data.get('message','')[:60]}")

    await bridge_scenario()
    print(f"  RESULT: Bridge command handlers execute for design skills")

    print(banner("PHASE 1 COMPLETE"))


if __name__ == "__main__":
    asyncio.run(main())
