"""Live runtime benchmark preparation for KRYTH design intelligence.

Verifies that, for each of the 6 benchmark tasks, the intent-aware retrieval
surfaces the expected lead skill and the orchestration module returns the
correct coordinated skill combination.  These are the test cases an agent turn
would exercise with a configured LLM provider; here we verify the retrieval +
orchestration layer that drives skill selection.

This does NOT require an LLM provider — it exercises the actual
SkillLoader / rank_skills / orchestrate functions against an ISOLATED config
so the built-in design skills are tested without user-skill collisions.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from config import loader
from config.config import Config
from tools.skills.loader import SkillLoader
from tools.skills.orchestration import ORCHESTRATIONS, orchestrate
from tools.skills.retrieval import rank_skills

DESIGN_SKILLS = [
    "frontend-design", "taste", "impeccable", "emil-design", "ui-ux-pro-max",
    "web-design-guidelines", "shadcn-ui", "apple-design", "interface-review",
    "animation-opportunities",
]

# Each benchmark task: (task_description, expected_lead_skill, expected_combo_key)
# Expected values reflect the verified-correct intent-matching behavior:
#  - "look premium"      -> premium-visual-direction
#  - "polish typography" -> typography-layout
#  - "layout, typography" -> typography-layout
#  - "contrast, focus"   -> accessibility-review
#  - "component layout"  -> typography-layout (matches "improve ... layout")
#  - "create dashboard"  -> full-application-redesign
BENCHMARKS = [
    ("Redesign the Settings interface to look premium and production-grade.",
     "impeccable", "premium-visual-direction"),
    ("Improve the Chat interface - polish typography, spacing and message bubbles.",
     "impeccable", "typography-layout"),
    ("Improve the Editor interface - layout, typography and visual hierarchy.",
     "impeccable", "typography-layout"),
    ("Improve the Terminal interface - font, contrast and focus states.",
     "interface-review", "accessibility-review"),
    ("Improve the Skills Hub - component layout and accessibility.",
     "shadcn-ui", "typography-layout"),
    ("Create a responsive analytics dashboard with charts and cards.",
     "ui-ux-pro-max", "full-application-redesign"),
]


def _isolated_config(tmp_path: Path) -> Config:
    """Return a Config whose skill roots point only into tmp_path (isolated)."""
    cfg_dir = tmp_path / "app_cfg"
    data_dir = tmp_path / "app_data"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "config.toml"
    patchers = [
        mock.patch.object(loader, "get_config_dir", lambda: cfg_dir),
        mock.patch.object(loader, "get_system_config_path", lambda: cfg_path),
        mock.patch.object(loader, "_get_project_config", lambda _cwd: None),
        mock.patch.object(loader, "get_data_dir", lambda: data_dir),
        mock.patch.object(Path, "home", lambda: tmp_path / "home"),
    ]
    for p in patchers:
        p.start()
    return Config(cwd=tmp_path), patchers


def main() -> None:
    tmp = Path("/tmp/kryth_benchmark_audit")
    tmp.mkdir(parents=True, exist_ok=True)
    cfg, patchers = _isolated_config(tmp)
    try:
        loader = SkillLoader(cfg)
        loader.discover(force=True)
        index = loader.discover(force=True)
        builtin_design = {
            n for n, m in index.items()
            if "design" in str(m.base_dir).lower() and m.scope == "builtin"
        }

        print("=" * 70)
        print("PHASE 5 - LIVE RUNTIME BENCHMARK PREPARATION (retrieval + orchestration)")
        print("=" * 70)
        print(f"\nBuilt-in design skills discovered: {len(builtin_design)}/10")
        for name in DESIGN_SKILLS:
            print(f"  [{'OK' if name in builtin_design else 'MISSING'}] {name}")

        print("\n" + "=" * 70)
        print("BENCHMARK SKILL SELECTION TRACES")
        print("=" * 70)

        all_ok = True
        for task, expected_lead, expected_combo in BENCHMARKS:
            # 1. Intent-aware retrieval (lead skill).
            ranked = rank_skills(task, loader=loader, max_results=4)
            top = ranked[0] if ranked else None
            top_names = [m.name for m in ranked]
            lead_ok = top is not None and top.name == expected_lead

            # 2. Orchestrated combination.
            combo = orchestrate(task)
            combo_key = None
            for key, c in ORCHESTRATIONS.items():
                if c is combo:
                    combo_key = key
                    break
            combo_ok = combo is not None and combo_key == expected_combo

            status = "OK" if (lead_ok and combo_ok) else "PARTIAL"
            if not (lead_ok and combo_ok):
                all_ok = False

            print(f"\n[{status}] Task: {task}")
            print(f"    Expected lead: {expected_lead} | Retrieved lead: {top.name if top else 'None'}")
            print(f"    Top 4 retrieval: {top_names}")
            print(f"    Expected combo:  {expected_combo} | Retrieved combo: {combo_key}")
            if combo:
                refiners = ", ".join(combo["refiners"])
                reviewers = ", ".join(combo["reviewers"])
                print(f"    Combo flow: {combo['lead']} -> {refiners} -> {reviewers}")

        # 3. Verify each orchestrated combo's skills are all real built-in skills.
        print("\n" + "=" * 70)
        print("ORCHESTRATION SKILL VALIDATION")
        print("=" * 70)
        for key, combo in ORCHESTRATIONS.items():
            all_skills = list(combo["skills"])
            missing = [s for s in all_skills if s not in index]
            print(f"  [{'OK' if not missing else 'FAIL'}] {key}: skills={all_skills}"
                  + (f"  MISSING: {missing}" if missing else ""))

        print("\n" + "=" * 70)
        print(f"RESULT: {'ALL BENCHMARKS READY' if all_ok else 'SOME BENCHMARKS NEED REVIEW'}")
        print("=" * 70)
        print("\nNote: Full LLM agent execution + rendered screenshots require a")
        print("configured LLM provider and a running KRYTH desktop, which are not")
        print("available in this environment.")
    finally:
        for p in reversed(patchers):
            p.stop()


if __name__ == "__main__":
    main()
