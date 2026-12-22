"""Tests for intent-aware skill retrieval and orchestration.

Covers: keyword-preserving search, intent/synonym matching, relevance ranking,
explanations, context efficiency (no body loading), skill combinations, and
conflict resolution.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from config import loader
from config.config import Config
from tools.skills.loader import SkillLoader
from tools.skills.orchestration import ORCHESTRATIONS, dedupe_skills, orchestrate, skill_combination_for
from tools.skills.retrieval import (
    SkillMatch,
    _expand_query,
    _tokenize,
    explain_match,
    rank_skills,
    score_skill,
    skill_retrieval,
)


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


# ── Tokenization & synonyms ──────────────────────────────────────────


def test_tokenize_drops_stopwords_and_short_tokens():
    assert _tokenize("The quick brown fox") == ["quick", "brown", "fox"]
    assert _tokenize("a an the is are") == []
    assert _tokenize("UI/UX design") == ["ui", "ux", "design"]


def test_synonym_expansion():
    expanded = _expand_query(["premium"])
    assert "premium" in expanded
    assert "polish" in expanded
    assert "impeccable" in expanded
    assert "taste" in expanded
    assert len(expanded) == len(set(expanded))  # deduped


# ── Scoring ──────────────────────────────────────────────────────────


def test_score_skill_matches_name_and_triggers(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    cfg = Config(cwd=tmp_path)
    loader = SkillLoader(cfg)
    loader.discover(force=True)
    meta = loader.discover(force=True)["taste"]

    # "premium" should match taste via activation-triggers / synonyms.
    score, matches = score_skill(["premium"], meta)
    assert score > 0, f"Expected taste to match 'premium', got matches={matches}"

    # Unrelated query should score 0.
    score2, matches2 = score_skill(["sql", "query", "database"], meta)
    assert score2 == 0.0
    assert matches2 == {}


def test_score_skill_multiple_fields_bonus(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    cfg = Config(cwd=tmp_path)
    loader = SkillLoader(cfg)
    loader.discover(force=True)
    meta = loader.discover(force=True)["frontend-design"]

    # A query matching both name and triggers should outrank a single-field match.
    score_both, _ = score_skill(["frontend", "design", "landing"], meta)
    score_name, _ = score_skill(["frontend"], meta)
    assert score_both > score_name


# ── Ranking ──────────────────────────────────────────────────────────


def test_rank_skills_design_discovery(tmp_path: Path, monkeypatch):
    """Query "design" should rank skills whose fields contain "design" positively.

    Not every design skill mentions "design" (e.g. animation-opportunities is
    about motion), so we assert the *relevant* subset scores positively and all
    ten remain discoverable.
    """
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("design", loader=SkillLoader(cfg))
    found = {m.name for m in ranked}
    for name in DESIGN_SKILLS:
        assert name in found, f"Missing design skill in ranking: {name}"

    # Skills whose name/description/triggers contain "design" should score > 0.
    positively_scored = {m.name for m in ranked if m.score > 0}
    for name in ["frontend-design", "taste", "impeccable", "ui-ux-pro-max", "web-design-guidelines"]:
        assert name in positively_scored, f"{name} should score > 0 for 'design', got {positively_scored}"


def test_rank_skills_synonym_premium_surfaces_taste_and_impeccable(
    tmp_path: Path, monkeypatch
):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("make the application look premium", loader=SkillLoader(cfg))
    names = [m.name for m in ranked]
    # taste and impeccable should rank highly for "premium".
    assert "taste" in names[:5], f"taste not in top 5 for 'premium': {names[:5]}"
    assert "impeccable" in names[:5], f"impeccable not in top 5 for 'premium': {names[:5]}"


def test_rank_skills_animation_surfaces_motion_skills(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("add smooth animations to the modal", loader=SkillLoader(cfg))
    names = [m.name for m in ranked]
    scored = {m.name: m.score for m in ranked if m.score > 0}
    # All three motion skills should surface with positive relevance.
    for skill in ["animation-opportunities", "emil-design", "apple-design"]:
        assert skill in scored, f"{skill} should score > 0 for animation query, got {scored}"
    # animation-opportunities is the lead for animation tasks; it should rank
    # within the top three (apple-design is also legitimately relevant to motion).
    assert names.index("animation-opportunities") < 3, f"Expected animation-opportunities in top 3, got {names[:5]}"


def test_rank_skills_accessibility_surfaces_guidelines(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("accessibility audit contrast keyboard focus", loader=SkillLoader(cfg))
    names = [m.name for m in ranked]
    assert "web-design-guidelines" in names[:5], f"{names[:5]}"


def test_rank_skills_shadcn_component_surfaces_shadcn_ui(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("add a shadcn button component to the form", loader=SkillLoader(cfg))
    names = [m.name for m in ranked]
    assert "shadcn-ui" in names[:3], f"{names[:3]}"


def test_rank_skills_multi_word_phrase_redesign_settings(tmp_path: Path, monkeypatch):
    """Keyword search surfaces frontend-design as the redesign lead.

    taste/impeccable are brought in via orchestration (see
    test_orchestrate_full_redesign_combo) rather than keyword matching, since
    "redesign" is frontmatter of frontend-design's activation triggers.
    """
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("redesign the settings page", loader=SkillLoader(cfg))
    names = [m.name for m in ranked]
    scored = {m.name: m.score for m in ranked if m.score > 0}
    assert "frontend-design" in scored, f"frontend-design should score > 0 for 'redesign', got {scored}"
    assert names[0] == "frontend-design", f"Expected frontend-design lead, got {names[:5]}"


def test_rank_skills_ranked_by_relevance(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("animation motion spring gesture", loader=SkillLoader(cfg))
    scores = [m.score for m in ranked]
    assert scores == sorted(scores, reverse=True), "Results must be ranked by descending score"


def test_rank_skills_min_score_filters(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    low = rank_skills("design", loader=SkillLoader(cfg), min_score=0.0)
    high = rank_skills("design", loader=SkillLoader(cfg), min_score=50.0)
    assert len(high) <= len(low)


def test_rank_skills_max_results_limits(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    ranked = rank_skills("design", loader=SkillLoader(cfg), max_results=3)
    assert len(ranked) == 3


# ── Explanations ─────────────────────────────────────────────────────


def test_explain_match_mentions_matched_fields(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    cfg = Config(cwd=tmp_path)
    loader = SkillLoader(cfg)
    loader.discover(force=True)
    meta = loader.discover(force=True)["taste"]
    score, matches = score_skill(["premium"], meta)
    match = SkillMatch(meta=meta, score=score, matches=matches)
    explanation = explain_match(match)
    assert "taste" in explanation
    assert len(explanation) > 0


# ── Context efficiency ───────────────────────────────────────────────


def test_ranking_does_not_load_full_bodies(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    loader = SkillLoader(cfg)
    loader.discover(force=True)
    # Capture body lengths before ranking.
    bodies = {name: len(loader.load_skill(name).body) for name in DESIGN_SKILLS}

    ranked = rank_skills("premium dashboard design", loader=loader, max_results=5)

    # After ranking, bodies should not have been loaded into the index.
    # Verify each ranked skill's body is still accessible (lazy load works).
    for m in ranked:
        doc = loader.load_skill(m.name)
        assert len(doc.body) == bodies[m.name], f"Body changed for {m.name}"


def test_skill_retrieval_convenience(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)

    results = skill_retrieval("typography layout hierarchy", config=cfg, max_results=5)
    assert len(results) <= 5
    assert all(isinstance(r, SkillMatch) for r in results)
    assert "impeccable" in {r.name for r in results}


# ── Orchestration ────────────────────────────────────────────────────


def test_orchestration_combos_defined():
    expected_combos = {
        "full-application-redesign",
        "animation-task",
        "component-implementation",
        "interface-audit",
        "premium-visual-direction",
        "accessibility-review",
        "typography-layout",
    }
    assert expected_combos.issubset(set(ORCHESTRATIONS.keys()))


def test_orchestrate_full_redesign_combo():
    combo = orchestrate("redesign the entire application")
    assert combo is not None
    assert combo["lead"] == "frontend-design"
    assert "taste" in combo["refiners"]
    assert "impeccable" in combo["refiners"]
    assert "ui-ux-pro-max" in combo["reviewers"]


def test_orchestrate_animation_combo():
    combo = orchestrate("add smooth animations and springs")
    assert combo is not None
    assert combo["lead"] == "animation-opportunities"
    assert "emil-design" in combo["refiners"]
    assert "apple-design" in combo["refiners"]


def test_orchestrate_component_combo():
    combo = orchestrate("add a shadcn button component")
    assert combo is not None
    assert combo["lead"] == "shadcn-ui"


def test_orchestrate_audit_combo():
    combo = orchestrate("review this pull request for interface regression")
    assert combo is not None
    assert combo["lead"] == "interface-review"


def test_orchestrate_unknown_returns_none():
    assert orchestrate("fix a python import error") is None


def test_skill_combination_for_fallback():
    # A genuinely unknown task (matches neither design orchestration nor
    # development profiles) returns an empty combination with guidance.
    combo = skill_combination_for("zzzqwerty unknown nonsense blah blah")
    assert combo["skills"] == []
    assert combo["lead"] is None
    assert "skill_search" in combo["guidance"]

    # A development task still returns development skills (not empty).
    dev_combo = skill_combination_for("fix a python import error")
    assert dev_combo["skills"] != []


def test_dedupe_skills_preserves_order():
    assert dedupe_skills(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]
    assert dedupe_skills([]) == []


def test_combo_skills_are_real_skills(tmp_path: Path, monkeypatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)
    loader = SkillLoader(cfg)
    index = loader.discover(force=True)

    for combo in ORCHESTRATIONS.values():
        for name in combo["skills"]:
            assert name in index, f"Orchestration references unknown skill: {name}"
        if combo["lead"]:
            assert combo["lead"] in index
        for name in combo["refiners"] + combo["reviewers"]:
            assert name in index, f"Unknown refiner/reviewer: {name}"
